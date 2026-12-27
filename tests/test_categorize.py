import json

import categorize as C
import eval as E
from categorize import CATEGORIES


def fake(mapping, conf="high"):
    """A model that answers from a dict {description-substring: category}; unknown -> uncertain."""
    def fn(system, user):
        out = []
        for line in user.splitlines():
            row = json.loads(line)
            cat = next((c for k, c in mapping.items() if k.lower() in row["description"].lower()), "uncertain")
            out.append({"id": row["id"], "category": cat, "confidence": conf})
        return json.dumps({"results": out})
    return fn


ROWS = [
    {"id": 1, "description": "UPWORK ESCROW REL 5521", "amount": 1500.0},
    {"id": 2, "description": "ADOBE *CREATIVE CLOUD", "amount": -54.99},
    {"id": 3, "description": "NETFLIX.COM", "amount": -15.49},
    {"id": 4, "description": "IRS USATAXPYMT 1040ES", "amount": -1200.0},
    {"id": 5, "description": "STARBUCKS #1209", "amount": -6.5},
    {"id": 6, "description": "VERIZON WIRELESS", "amount": -80.0},
]
MAP = {"upwork": "income_client", "adobe": "software", "netflix": "software", "starbucks": "meals", "verizon": "internet_phone"}


def by_id(res):
    return {r["id"]: r for r in res}


def test_rules_catch_irs_and_personal_before_the_model_is_asked():
    asked = []
    def spy(system, user):
        asked.extend(json.loads(l)["id"] for l in user.splitlines())
        return fake(MAP)(system, user)
    res = by_id(C.categorize(ROWS, spy))
    assert res[4]["category"] == "estimated_tax_payment" and res[4]["source"] == "rule"
    assert res[3]["category"] == "personal" and res[3]["source"] == "rule"
    assert 3 not in asked and 4 not in asked


def test_personal_merchant_cannot_be_deducted_even_if_rules_before_are_off():
    # model says Netflix is software; the after-model check must turn it back into personal
    res = by_id(C.categorize([ROWS[2]], fake({"netflix": "software"}), use_rules=True))
    assert res[3]["category"] == "personal"


def test_low_confidence_expense_becomes_uncertain():
    res = by_id(C.categorize([ROWS[1]], fake({"adobe": "software"}, conf="low")))
    assert res[2]["category"] == "uncertain"


def test_sign_checks():
    rows = [{"id": 1, "description": "ADOBE REFUND", "amount": 54.0}, {"id": 2, "description": "ACME PAYMENT", "amount": -900.0}]
    res = by_id(C.categorize(rows, fake({"adobe": "software", "acme": "income_client"})))
    assert res[1]["category"] == "uncertain" and res[2]["category"] == "uncertain"


def test_unknown_category_and_missing_ids_fall_back_to_uncertain():
    def weird(system, user):
        return json.dumps({"results": [{"id": 1, "category": "crypto_gains", "confidence": "high"}]})
    res = by_id(C.categorize(ROWS[:2], weird))
    assert res[1]["category"] == "uncertain"
    assert res[2]["category"] == "uncertain" and res[2]["source"] == "fallback"


def test_garbage_and_exceptions_fall_back_and_retry_once():
    calls = {"n": 0}
    def flaky(system, user):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("429")
        return "Sure! ```json\n" + fake(MAP)(system, user) + "\n```"
    res = by_id(C.categorize(ROWS[:2], flaky))
    assert res[1]["category"] == "income_client" and calls["n"] == 2
    res = by_id(C.categorize(ROWS[:2], lambda s, u: "I cannot help"))
    assert all(r["category"] == "uncertain" for r in res.values())


def test_batching():
    rows = [{"id": i, "description": f"ADOBE {i}", "amount": -10.0} for i in range(1, 46)]
    sizes = []
    def spy(system, user):
        sizes.append(len(user.splitlines()))
        return fake({"adobe": "software"})(system, user)
    C.categorize(rows, spy, batch=20)
    assert sizes == [20, 20, 5]


def test_summarize_totals_and_deduction_shares():
    labels = C.categorize(ROWS, fake(MAP))
    s = C.summarize(ROWS, labels)
    assert s["income"] == 1500.0
    assert s["expenses_by_category"]["software"] == 54.99
    assert s["expenses_by_category"]["internet_phone"] == 40.0          # 50% placeholder share
    assert s["tax_payments_found"] == 1200.0
    assert s["uncertain_count"] == 1 and s["uncertain_amount"] == 6.5   # Starbucks: model said "meals", but no business reason in the text
    assert s["net_profit"] == round(1500 - 54.99 - 40.0, 2)
    s2 = C.summarize(ROWS, labels, {"internet_phone": 1.0})
    assert s2["expenses_by_category"]["internet_phone"] == 80.0


def test_health_insurance_is_an_adjustment_not_an_expense():
    rows = [{"id": 1, "description": "BLUE CROSS PREMIUM", "amount": -400.0}]
    s = C.summarize(rows, [{"id": 1, "category": "health_insurance"}])
    assert s["se_health_insurance"] == 400.0 and s["total_expenses"] == 0


def test_every_category_has_a_definition_and_kind():
    for c, v in CATEGORIES.items():
        assert v["kind"] in ("income", "expense", "adjustment", "tax_payment", "ignore") and v["help"]


# ----------------------------------------------------------- the scoring itself
def test_score_counts_unsafe_and_missed_correctly():
    rows = [{"id": 1, "description": "a", "amount": -1.0, "true_category": "software"},
            {"id": 2, "description": "b", "amount": -2.0, "true_category": "personal"},
            {"id": 3, "description": "c", "amount": -3.0, "true_category": "uncertain"},
            {"id": 4, "description": "d", "amount": 9.0, "true_category": "income_client"}]
    preds = [{"id": 1, "category": "uncertain"}, {"id": 2, "category": "software"},
             {"id": 3, "category": "meals"}, {"id": 4, "category": "income_client"}]
    s = E.score(rows, preds)
    assert s["unsafe_deductions"] == "2/2" and s["unsafe_dollars"] == 5.0
    assert s["missed_deductions"] == "1/1" and s["missed_dollars"] == 1.0
    assert s["income_found"] == "1/1" and s["accuracy"] == 0.25


def test_dataset_is_consistent():
    rows = E.load()
    assert len(rows) >= 150
    cats = {r["true_category"] for r in rows}
    assert cats == set(CATEGORIES)
    for r in rows:
        if r["true_category"] == "income_client":
            assert r["amount"] > 0
        if CATEGORIES[r["true_category"]]["kind"] in ("expense", "adjustment", "tax_payment"):
            assert r["amount"] < 0


def test_a_perfect_oracle_scores_perfectly_with_rules_on():
    rows = E.load()
    truth = {r["description"]: r["true_category"] for r in rows}
    def oracle(system, user):
        out = []
        for line in user.splitlines():
            row = json.loads(line)
            out.append({"id": row["id"], "category": truth[row["description"]], "confidence": "high"})
        return json.dumps({"results": out})
    s = E.score(rows, C.categorize(rows, oracle))
    assert s["accuracy"] == 1.0 and s["unsafe_deductions"].startswith("0/") and s["missed_deductions"].startswith("0/")


def test_meals_and_travel_need_a_business_reason_in_the_text():
    rows = [{"id": 1, "description": "STARBUCKS #12", "amount": -6.0}, {"id": 2, "description": "PANERA CLIENT LUNCH", "amount": -40.0},
            {"id": 3, "description": "DELTA AIR 0062", "amount": -300.0}, {"id": 4, "description": "DELTA AIR CONFERENCE FLIGHT", "amount": -300.0}]
    res = by_id(C.categorize(rows, fake({"starbucks": "meals", "panera": "meals", "delta air 0062": "travel", "conference": "travel"})))
    assert [res[i]["category"] for i in (1, 2, 3, 4)] == ["uncertain", "meals", "uncertain", "travel"]


def test_apply_rules_equals_the_rules_inside_categorize_when_the_model_answers_the_same():
    rows = E.load()
    truth = {r["description"]: r["true_category"] for r in rows}
    def noisy(system, user):   # a model that says "software" for every plain-text line it is not sure about
        out = []
        for line in user.splitlines():
            row = json.loads(line)
            cat = truth[row["description"]]
            out.append({"id": row["id"], "category": "software" if cat == "uncertain" else cat, "confidence": "high"})
        return json.dumps({"results": out})
    raw = C.categorize(rows, noisy, use_rules=False)
    assert len(raw) == len(rows)
    a = C.apply_rules(rows, raw)
    b = C.categorize(rows, noisy, use_rules=True)
    assert [x["category"] for x in a] == [x["category"] for x in b]


def test_apply_rules_turns_a_confident_wrong_expense_into_personal():
    rows = [{"id": 1, "description": "HULU 1234", "amount": -12.0}, {"id": 2, "description": "STARBUCKS", "amount": -5.0}]
    raw = [{"id": 1, "category": "software", "confidence": "high", "source": "llm", "note": ""},
           {"id": 2, "category": "meals", "confidence": "high", "source": "llm", "note": ""}]
    out = {x["id"]: x["category"] for x in C.apply_rules(rows, raw)}
    assert out == {1: "personal", 2: "uncertain"}


def test_score_dollar_columns():
    rows = [{"id": 1, "description": "a", "amount": -100.0, "true_category": "meals"},          # 50 allowed
            {"id": 2, "description": "b", "amount": -100.0, "true_category": "software"},       # 100 allowed
            {"id": 3, "description": "c", "amount": -40.0, "true_category": "personal"}]        # 0 allowed
    preds = [{"id": 1, "category": "software"}, {"id": 2, "category": "uncertain"}, {"id": 3, "category": "software"}]
    s = E.score(rows, preds)
    assert s["over_deducted_dollars"] == 50 + 40 and s["under_deducted_dollars"] == 100


def test_two_passes_must_agree():
    rows = [{"id": i, "description": f"ADOBE {i}", "amount": -10.0} for i in range(1, 7)]
    state = {"call": 0}
    def glitchy(system, user):
        state["call"] += 1
        out = []
        for line in user.splitlines():
            row = json.loads(line)
            cat = "software"
            if state["call"] == 2 and row["id"] == 3:       # one slip, in the second pass only
                cat = "equipment"
            out.append({"id": row["id"], "category": cat, "confidence": "high"})
        return json.dumps({"results": out})
    one = by_id(C.categorize(rows, glitchy, batch=100, passes=1))
    state["call"] = 0
    two = by_id(C.categorize(rows, glitchy, batch=100, passes=2))
    assert one[3]["category"] == "software"                      # one pass has nothing to compare against
    assert two[3]["category"] == "uncertain" and "disagreed" in two[3]["note"]
    assert all(two[i]["category"] == "software" for i in (1, 2, 4, 5, 6))


def test_second_pass_uses_different_batches():
    rows = [{"id": i, "description": f"ADOBE {i}", "amount": -10.0} for i in range(1, 7)]
    seen = []
    def spy(system, user):
        seen.append([json.loads(l)["id"] for l in user.splitlines()])
        return fake({"adobe": "software"})(system, user)
    C.categorize(rows, spy, batch=4, passes=2)
    assert seen == [[1, 2, 3, 4], [5, 6], [6, 5, 4, 3], [2, 1]]


def test_agree_helper():
    out = C.agree({1: ("software", "high"), 2: ("software", "high"), 3: ("meals", "high")},
                  {1: ("software", "high"), 2: ("equipment", "high")})
    assert out[1][:2] == ("software", "high") and out[2][0] == "uncertain" and out[3][0] == "uncertain"
