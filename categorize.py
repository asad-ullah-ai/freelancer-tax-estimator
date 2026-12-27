"""Turn raw bank lines into tax categories. The LLM only picks a LABEL for each line.

It never decides an amount, a deduction percentage or a tax number. Those come from the table below and from
tax_engine.py. Everything the model is not sure about, or that breaks a rule, becomes `uncertain`, and
`uncertain` is never deducted until a human changes it.
"""
from __future__ import annotations

import json
import re

# kind: income | expense | adjustment | tax_payment | ignore
# deduct: share of the amount that counts (an ASSUMPTION the user can change in the app)
CATEGORIES = {
    "income_client": {"kind": "income", "deduct": None, "help": "money in from a client or a freelance platform payout"},
    "software": {"kind": "expense", "deduct": 1.0, "help": "software / SaaS / cloud / dev tools used for the work"},
    "equipment": {"kind": "expense", "deduct": 1.0, "help": "computer, monitor, camera, microphone or other work gear (the item is named)"},
    "office_supplies": {"kind": "expense", "deduct": 1.0, "help": "paper, ink, postage, printing, stationery"},
    "internet_phone": {"kind": "expense", "deduct": 0.5, "help": "internet or mobile phone bill (only the business share counts; 50% is a placeholder)"},
    "advertising": {"kind": "expense", "deduct": 1.0, "help": "ads, business cards, email marketing, design tools for marketing"},
    "professional_fees": {"kind": "expense", "deduct": 1.0, "help": "lawyer, accountant, bookkeeper, tax prep for the business"},
    "education": {"kind": "expense", "deduct": 1.0, "help": "courses, books, conferences clearly related to the person's current work"},
    "travel": {"kind": "expense", "deduct": 1.0, "help": "flights, hotels, trains stated as for a client, conference or work trip"},
    "meals": {"kind": "expense", "deduct": 0.5, "help": "meal stated as with a client or business purpose (50% by law)"},
    "platform_fees": {"kind": "expense", "deduct": 1.0, "help": "Upwork/Fiverr/PayPal/Stripe/Wise fees"},
    "bank_fees": {"kind": "expense", "deduct": 1.0, "help": "bank account or wire fees"},
    "health_insurance": {"kind": "adjustment", "deduct": 1.0, "help": "health insurance premium (self-employed health insurance deduction, not a Schedule C expense)"},
    "estimated_tax_payment": {"kind": "tax_payment", "deduct": None, "help": "payment to the IRS (1040-ES / EFTPS / USATAXPYMT)"},
    "transfer": {"kind": "ignore", "deduct": None, "help": "move of own money: savings, owner draw, credit card payment, ATM cash"},
    "personal": {"kind": "ignore", "deduct": None, "help": "clearly personal: streaming, groceries, food delivery, gym, rent, clothes, entertainment"},
    "uncertain": {"kind": "ignore", "deduct": None, "help": "cannot tell from the text: restaurants, fuel, big-box stores, Amazon, Uber, Venmo, checks"},
}
EXPENSE_LIKE = {c for c, v in CATEGORIES.items() if v["kind"] in ("expense", "adjustment")}

# Deterministic rules ------------------------------------------------------------------
_IRS = re.compile(r"usataxpymt|eftps|irs\s*treas|us\s*treasury", re.I)
_CLEARLY_PERSONAL = re.compile(
    r"netflix|spotify|hulu|disney\s*\+?\s*plus|disney\+|hbo\s*max|doordash|uber\s*eats|grubhub|instacart|"
    r"kroger|whole\s*f(oo)?ds|wholefds|trader\s*joe|aldi\b|planet\s*fitness|amc\s*theat|steam\s*games|youtube\s*premium", re.I)


# Some categories are only believable when the bank line itself gives a business reason.
_NEEDS_HINT = {
    "meals": re.compile(r"client|business|meeting|team|customer|conference", re.I),
    "travel": re.compile(r"client|business|meeting|conference|site\s*visit|work\s*trip|customer", re.I),
}


def rule_before_llm(desc: str, amount: float):
    """Return (category, reason) when a rule settles it without asking the model."""
    if _IRS.search(desc) and amount < 0:
        return "estimated_tax_payment", "IRS payment (confirm it is for this tax year)"
    if _CLEARLY_PERSONAL.search(desc):
        return "personal", "known personal merchant"
    return None


def rule_after_llm(desc: str, amount: float, cat: str, conf: str):
    """Safety checks on what the model said. Returns (category, reason)."""
    if cat not in CATEGORIES:
        return "uncertain", "model gave an unknown category"
    if conf != "high" and cat not in ("uncertain", "personal", "transfer"):
        return "uncertain", "model was not confident"
    kind = CATEGORIES[cat]["kind"]
    if kind == "income" and amount <= 0:
        return "uncertain", "labeled income but money went out"
    if kind in ("expense", "adjustment", "tax_payment") and amount >= 0:
        return "uncertain", "labeled an expense but money came in (refund?)"
    if _CLEARLY_PERSONAL.search(desc) and cat in EXPENSE_LIKE:
        return "personal", "known personal merchant"
    if cat in _NEEDS_HINT and not _NEEDS_HINT[cat].search(desc):
        return "uncertain", f"{cat} needs a business reason in the text (client, meeting, conference...)"
    return cat, ""


# LLM call -----------------------------------------------------------------------------
def _system(occupation: str) -> str:
    cats = "\n".join(f"- {k}: {v['help']}" for k, v in CATEGORIES.items())
    return (
        f"You label bank transactions for a US freelancer ({occupation}) who is preparing a tax estimate.\n"
        "For each line choose exactly one category:\n" + cats + "\n\n"
        "Rules:\n"
        "- Use only what the text says. If a restaurant, gas station, big-box store, Amazon, Uber, Venmo or check has no business hint, answer uncertain.\n"
        "- Wrongly calling a personal purchase a business expense is the worst mistake. When unsure, answer uncertain.\n"
        "- amount > 0 means money came in; amount < 0 means money went out.\n"
        'Reply with JSON only: {"results":[{"id":1,"category":"software","confidence":"high"}]} with confidence "high" or "low". No other text.'
    )


def _parse(text: str) -> dict:
    """id -> (category, confidence). Tolerates code fences and stray text; returns {} if nothing usable."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except ValueError:
        return {}
    out = {}
    for item in data.get("results", []) if isinstance(data, dict) else []:
        if isinstance(item, dict) and "id" in item:
            try:
                out[int(item["id"])] = (str(item.get("category", "")).strip().lower(), str(item.get("confidence", "low")).strip().lower())
            except (TypeError, ValueError):
                continue
    return out


def _ask(pending: list, llm_fn, system: str, batch: int) -> dict:
    """Ask the model about `pending` rows in batches. Returns {id: (category, confidence)} for the ids it answered."""
    got = {}
    for i in range(0, len(pending), batch):
        chunk = pending[i:i + batch]
        user = "\n".join(f'{{"id": {r["id"]}, "description": {json.dumps(r["description"])}, "amount": {float(r["amount"]):.2f}}}' for r in chunk)
        parsed = {}
        for _ in range(2):  # one retry if the reply is unusable
            try:
                parsed = _parse(llm_fn(system, user))
            except Exception:  # noqa: BLE001  (network / rate limit: treated as an unusable reply)
                parsed = {}
            if parsed:
                break
        got.update({k: v for k, v in parsed.items() if k in {r["id"] for r in chunk}})
    return got


def agree(first: dict, second: dict) -> dict:
    """Keep a label only when two separate passes gave the same category; otherwise `uncertain`.

    Catches the model's occasional slip (a batch whose answers land on the wrong lines). Returns
    {id: (category, confidence, note)}.
    """
    out = {}
    for i in set(first) | set(second):
        a, b = first.get(i), second.get(i)
        if a and b and a[0] == b[0]:
            out[i] = (a[0], "high" if a[1] == b[1] == "high" else "low", "")
        elif a and b:
            out[i] = ("uncertain", "low", f"two passes disagreed ({a[0]} vs {b[0]})")
        else:
            out[i] = ("uncertain", "low", "model gave no usable answer for this line")
    return out


def categorize(rows: list, llm_fn, occupation: str = "freelance data analyst or developer", batch: int = 20,
               use_rules: bool = True, passes: int = 1) -> list:
    """rows: [{"id", "description", "amount"}]. llm_fn(system, user) -> text.

    passes=2 asks the model twice (second time in reverse order, so batches contain different lines) and keeps only
    labels both passes agree on. Returns one dict per row: id, category, confidence, source ('rule'|'llm'|'fallback'), note.
    """
    result = {}
    pending = []
    for r in rows:
        hit = rule_before_llm(r["description"], float(r["amount"])) if use_rules else None
        if hit:
            result[r["id"]] = {"id": r["id"], "category": hit[0], "confidence": "high", "source": "rule", "note": hit[1]}
        else:
            pending.append(r)
    system = _system(occupation)
    first = _ask(pending, llm_fn, system, batch)
    if passes >= 2:
        merged = agree(first, _ask(list(reversed(pending)), llm_fn, system, batch))
    else:
        merged = {i: (c, cf, "") for i, (c, cf) in first.items()}
    for r in pending:
        if r["id"] in merged:
            cat, conf, why = merged[r["id"]]
            raw = cat
            if use_rules:
                cat, note = rule_after_llm(r["description"], float(r["amount"]), cat, conf)
            else:
                note = "" if cat in CATEGORIES else "unknown category"
                cat = cat if cat in CATEGORIES else "uncertain"
            result[r["id"]] = {"id": r["id"], "category": cat, "confidence": conf, "source": "llm", "note": note or why, "raw": raw}
        else:
            result[r["id"]] = {"id": r["id"], "category": "uncertain", "confidence": "low", "source": "fallback",
                               "note": "model gave no usable answer for this line"}
    return [result[r["id"]] for r in rows]


def apply_rules(rows: list, raw_labels: list) -> list:
    """Put the same safety rules on top of labels the model already gave (no new model call).

    raw_labels: output of categorize(..., use_rules=False). Used by eval.py so "model alone" and "model + rules"
    are judged on the SAME answers, which a second live run cannot give you (the model varies a little between runs).
    """
    raw = {p["id"]: p for p in raw_labels}
    out = []
    for r in rows:
        desc, amt = r["description"], float(r["amount"])
        hit = rule_before_llm(desc, amt)
        if hit:
            out.append({"id": r["id"], "category": hit[0], "confidence": "high", "source": "rule", "note": hit[1]})
            continue
        p = raw[r["id"]]
        cat, note = rule_after_llm(desc, amt, p["category"], p["confidence"])
        out.append({**p, "category": cat, "note": note})
    return out


# From labeled lines to tax inputs ---------------------------------------------------------
def summarize(rows: list, labels: list, deduct_overrides: dict | None = None) -> dict:
    """Totals for the tax engine. `labels` is the list returned by categorize() (or the user's edited version)."""
    ov = deduct_overrides or {}
    by = {l["id"]: l["category"] for l in labels}
    income = 0.0
    expenses, adjustments, tax_paid, review = {}, 0.0, 0.0, 0.0
    review_n = 0
    for r in rows:
        cat, amt = by[r["id"]], float(r["amount"])
        kind = CATEGORIES[cat]["kind"]
        if kind == "income":
            income += amt
        elif kind == "expense":
            share = ov.get(cat, CATEGORIES[cat]["deduct"])
            expenses[cat] = expenses.get(cat, 0.0) + abs(amt) * share
        elif kind == "adjustment":
            adjustments += abs(amt) * ov.get(cat, CATEGORIES[cat]["deduct"])
        elif kind == "tax_payment":
            tax_paid += abs(amt)
        elif cat == "uncertain":
            review += abs(amt)
            review_n += 1
    total_exp = sum(expenses.values())
    return {"income": round(income, 2), "expenses_by_category": {k: round(v, 2) for k, v in expenses.items()},
            "total_expenses": round(total_exp, 2), "net_profit": round(income - total_exp, 2),
            "se_health_insurance": round(adjustments, 2), "tax_payments_found": round(tax_paid, 2),
            "uncertain_count": review_n, "uncertain_amount": round(review, 2)}
