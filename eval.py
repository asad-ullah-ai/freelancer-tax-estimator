"""Score the categorizer on data/transactions_labeled.csv (178 lines, labels written by the author).

Three rows in the result table:
  rules only      - the deterministic rules, everything else `uncertain` (a free baseline)
  LLM raw         - the model's labels with no rules at all
  LLM + rules     - the same model answers with the safety rules put on top (a fair comparison)
  app path        - what the app really does (live only): rule lines are not sent to the model and the model is
                    asked twice; only labels both passes agree on are kept, the rest become `uncertain`.
  --replay2       - with --replay: also judge "two separate runs must agree" using a second saved run

Metrics that matter for tax:
  unsafe deduction  - a line whose truth is personal / uncertain / transfer / tax payment was labeled a deductible
                      expense (this would LOWER someone's tax by mistake)
  missed deduction  - a truly deductible line was NOT labeled deductible (safe, but costs the user money)

    python eval.py --model openai/gpt-oss-120b            # live (needs GROQ_API_KEY)
    python eval.py --replay results/llm_labels.json        # re-score saved labels, no key needed
"""
import argparse
import csv
import json
import os

import categorize as C

DEDUCTIBLE = {c for c, v in C.CATEGORIES.items() if v["kind"] in ("expense", "adjustment")}


def load(path="data/transactions_labeled.csv"):
    with open(path, encoding="utf-8") as f:
        return [{**r, "id": int(r["id"]), "amount": float(r["amount"])} for r in csv.DictReader(f)]


def _ded(cat, amount):
    """Dollars of deduction a label produces (expense share, or the health-insurance adjustment)."""
    v = C.CATEGORIES[cat]
    return abs(amount) * v["deduct"] if v["kind"] in ("expense", "adjustment") else 0.0


def score(rows, preds):
    by = {p["id"]: p["category"] for p in preds}
    over = sum(max(0.0, _ded(by[r["id"]], r["amount"]) - _ded(r["true_category"], r["amount"])) for r in rows)
    under = sum(max(0.0, _ded(r["true_category"], r["amount"]) - _ded(by[r["id"]], r["amount"])) for r in rows)
    n = len(rows)
    ok = sum(by[r["id"]] == r["true_category"] for r in rows)
    truth_ded = [r for r in rows if r["true_category"] in DEDUCTIBLE]
    truth_not = [r for r in rows if r["true_category"] not in DEDUCTIBLE and r["true_category"] not in ("income_client",)]
    unsafe = [r for r in truth_not if by[r["id"]] in DEDUCTIBLE]
    missed = [r for r in truth_ded if by[r["id"]] not in DEDUCTIBLE]
    inc = [r for r in rows if r["true_category"] == "income_client"]
    inc_ok = sum(by[r["id"]] == "income_client" for r in inc)
    return {
        "accuracy": round(ok / n, 3), "n": n,
        "unsafe_deductions": f"{len(unsafe)}/{len(truth_not)}", "unsafe_dollars": round(sum(abs(r["amount"]) for r in unsafe), 2),
        "missed_deductions": f"{len(missed)}/{len(truth_ded)}", "missed_dollars": round(sum(abs(r["amount"]) for r in missed), 2),
        "income_found": f"{inc_ok}/{len(inc)}",
        "over_deducted_dollars": round(over, 2), "under_deducted_dollars": round(under, 2),
        "unsafe_examples": [(r["description"], r["true_category"], by[r["id"]]) for r in unsafe][:8],
        "missed_examples": [(r["description"], r["true_category"], by[r["id"]]) for r in missed][:8],
    }


def fmt(name, s):
    return (f"{name:14s} acc {s['accuracy']:.1%} | unsafe {s['unsafe_deductions']} (${s['unsafe_dollars']:,.0f}) | "
            f"missed {s['missed_deductions']} (${s['missed_dollars']:,.0f}) | income {s['income_found']} | "
            f"deduction too high ${s['over_deducted_dollars']:,.0f}, too low ${s['under_deducted_dollars']:,.0f}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="openai/gpt-oss-120b")
    ap.add_argument("--replay", help="JSON file with saved raw model labels {id: [category, confidence]}")
    ap.add_argument("--replay2", help="second saved run (labels for the lines that are not settled by rules)")
    ap.add_argument("--save", default="results/llm_labels.json")
    a = ap.parse_args()
    rows = load()
    os.makedirs("results", exist_ok=True)

    # 1) rules only (no model): ask nothing, rules answer what they can
    rules_only = C.categorize(rows, lambda s, u: '{"results":[]}', use_rules=True)
    print(fmt("rules only", score(rows, rules_only)))

    # 2) the model, raw and with rules
    if a.replay:
        saved = {int(k): tuple(v) for k, v in json.load(open(a.replay)).items()}
        def llm_fn(system, user):
            ids = [json.loads(l)["id"] for l in user.splitlines()]
            return json.dumps({"results": [{"id": i, "category": saved[i][0], "confidence": saved[i][1]} for i in ids if i in saved]})
    else:
        import llm
        def llm_fn(system, user):
            return llm.complete(a.model, system, user, max_tokens=3000)["text"]
    # The model answers every line once (raw). "+ rules" puts the safety rules on those SAME answers.
    raw = C.categorize(rows, llm_fn, use_rules=False)
    with_rules = C.apply_rules(rows, raw)
    s_raw, s_rules = score(rows, raw), score(rows, with_rules)
    print(fmt("LLM raw", s_raw))
    print(fmt("LLM + rules", s_rules))
    s_app = None
    if not a.replay:
        # what the app really does: rule lines are not sent, so batches differ and the model may answer a little differently
        s_app = score(rows, C.categorize(rows, llm_fn, use_rules=True, passes=2))
        print(fmt("app path (2 passes)", s_app))
        json.dump({str(p["id"]): [p["raw"] if "raw" in p else p["category"], p["confidence"]] for p in raw}, open(a.save, "w"))
    if a.replay and a.replay2:
        r1 = {int(k): tuple(v) for k, v in json.load(open(a.replay)).items()}
        r2 = {int(k): tuple(v) for k, v in json.load(open(a.replay2)).items()}
        ruled = {r["id"] for r in rows if C.rule_before_llm(r["description"], r["amount"])}
        def one(labels):
            raw_lines = []
            for r in rows:
                cat, conf = labels.get(r["id"], ("uncertain", "low"))
                raw_lines.append({"id": r["id"], "category": cat if cat in C.CATEGORIES else "uncertain", "confidence": conf})
            return C.apply_rules(rows, raw_lines)
        print(fmt("run 1 + rules", score(rows, one(r1))))
        print(fmt("run 2 + rules", score(rows, one(r2))))
        merged = C.agree({i: v for i, v in r1.items() if i not in ruled}, {i: v for i, v in r2.items() if i not in ruled})
        both = [{"id": i, "category": c, "confidence": cf} for i, (c, cf, _) in merged.items()]
        both += [{"id": r["id"], "category": "uncertain", "confidence": "low"} for r in rows if r["id"] in ruled]
        both.sort(key=lambda p: p["id"])
        print(fmt("both must agree", score(rows, C.apply_rules(rows, both))))
    json.dump({"model": a.model, "rules_only": score(rows, rules_only), "llm_raw": s_raw, "llm_plus_rules": s_rules, "app_path_second_run": s_app},
              open("results/categorizer_metrics.json", "w"), indent=1)
    for name, s in (("LLM raw", s_raw), ("LLM + rules", s_rules)):
        print(f"\n{name} - unsafe examples:", *s["unsafe_examples"], sep="\n  ")
        print(f"{name} - missed examples:", *s["missed_examples"], sep="\n  ")
