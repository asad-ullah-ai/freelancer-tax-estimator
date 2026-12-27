"""Deterministic US federal tax estimate for a single freelancer (no LLM anywhere in here).

Scope on purpose: single filer, federal only, standard deduction, income from a freelance
business (Schedule C) plus optional W-2 wages. No credits, no itemizing, no state tax.
Anything outside that scope is reported in `warnings`, not silently guessed.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field, asdict
from datetime import date, timedelta

_HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(_HERE, "tax_data.json"), encoding="utf-8") as _f:
    DATA = json.load(_f)

SE = DATA["se_tax"]
EST = DATA["estimated_tax"]
SUPPORTED_YEARS = [int(y) for y, v in DATA["years"].items() if v["use"] == "supported"]
ALL_YEARS = [int(y) for y in DATA["years"]]


def year_data(year: int) -> dict:
    try:
        return DATA["years"][str(year)]
    except KeyError:
        raise ValueError(f"No tax data for {year}. Known years: {ALL_YEARS}") from None


def bracket_tax(taxable_income: float, year: int) -> float:
    """Ordinary income tax, single filer, from the bracket floors and rates."""
    d = year_data(year)
    floors, rates = d["bracket_floors"], d["rates"]
    tax = 0.0
    for i, rate in enumerate(rates):
        lo = floors[i]
        hi = floors[i + 1] if i + 1 < len(floors) else float("inf")
        if taxable_income > lo:
            tax += (min(taxable_income, hi) - lo) * rate
    return tax


@dataclass
class TaxResult:
    year: int
    net_profit: float
    w2_wages: float
    se_deductions: float
    se_net_earnings: float = 0.0
    social_security_tax: float = 0.0
    medicare_tax: float = 0.0
    additional_medicare_tax: float = 0.0
    se_tax: float = 0.0
    half_se_tax: float = 0.0
    agi: float = 0.0
    standard_deduction: float = 0.0
    taxable_before_qbi: float = 0.0
    qbi_deduction: float = 0.0
    taxable_income: float = 0.0
    income_tax: float = 0.0
    total_tax: float = 0.0
    effective_rate_on_profit: float = 0.0
    warnings: list = field(default_factory=list)

    def as_dict(self):
        return asdict(self)


def estimate_tax(year: int, net_profit: float, w2_wages: float = 0.0, se_deductions: float = 0.0) -> TaxResult:
    """Federal tax for one year.

    net_profit    -- freelance income minus business expenses (Schedule C, before SE tax)
    w2_wages      -- wages from a regular job in the same year (affects the Social Security cap)
    se_deductions -- self-employed health insurance + retirement plan contributions for the business
    """
    d = year_data(year)
    r = TaxResult(year=year, net_profit=net_profit, w2_wages=w2_wages, se_deductions=se_deductions)
    if year not in SUPPORTED_YEARS:
        r.warnings.append(f"{year} is only used for validation, not for planning.")
    if net_profit < 0:
        r.warnings.append("Net profit is negative: this tool treats it as 0 for SE tax and does not carry a loss.")
    profit = max(net_profit, 0.0)

    # --- self-employment tax (Schedule SE) ---
    net_earn = profit * SE["net_earnings_factor"]
    r.se_net_earnings = net_earn
    if net_earn >= SE["min_net_earnings"]:
        room = max(0.0, d["ss_wage_base"] - w2_wages)  # W-2 wages use up the Social Security cap first
        r.social_security_tax = SE["social_security_rate"] * min(net_earn, room)
        r.medicare_tax = SE["medicare_rate"] * net_earn
    else:
        net_earn = 0.0
        if profit > 0:
            r.warnings.append("Net earnings under $400: no self-employment tax.")
    r.additional_medicare_tax = SE["additional_medicare_rate"] * max(0.0, w2_wages + net_earn - SE["additional_medicare_threshold_single"])
    r.se_tax = r.social_security_tax + r.medicare_tax
    r.half_se_tax = r.se_tax / 2

    # --- income tax ---
    r.agi = w2_wages + profit - r.half_se_tax - se_deductions
    r.standard_deduction = d["standard_deduction"]
    r.taxable_before_qbi = max(0.0, r.agi - r.standard_deduction)

    qbi_income = profit - r.half_se_tax - se_deductions
    if r.taxable_before_qbi > d["qbi_threshold"]:
        r.qbi_deduction = 0.0
        r.warnings.append(
            f"Taxable income is above the QBI threshold (${d['qbi_threshold']:,}). The QBI deduction needs rules "
            "this tool does not model, so it is set to 0 and the estimate may be too HIGH. See a tax professional."
        )
    elif qbi_income > 0:
        r.qbi_deduction = min(0.20 * qbi_income, 0.20 * r.taxable_before_qbi)
        if d["qbi_min_deduction"] and qbi_income >= d["qbi_min_aggregate"]:
            r.qbi_deduction = max(r.qbi_deduction, min(d["qbi_min_deduction"], r.taxable_before_qbi))
    r.taxable_income = max(0.0, r.taxable_before_qbi - r.qbi_deduction)
    r.income_tax = bracket_tax(r.taxable_income, year)

    r.total_tax = r.income_tax + r.se_tax + r.additional_medicare_tax
    r.effective_rate_on_profit = (r.total_tax / profit) if profit > 0 else 0.0
    return r


# ---------------------------------------------------------------- due dates

def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def _holidays(year: int) -> set:
    """Federal legal holidays that can fall on 15 Jan / 15 Apr / 15 Jun / 15 Sep (plus DC Emancipation Day)."""
    hol = {_nth_weekday(year, 1, 0, 3)}                       # Martin Luther King Jr. Day
    hol.add(_nth_weekday(year, 9, 0, 1))                      # Labor Day (1-7 Sep, cannot hit the 15th; harmless)
    emancipation = date(year, 4, 16)                          # applies to the 15 April deadline
    if emancipation.weekday() == 5:
        emancipation -= timedelta(days=1)
    elif emancipation.weekday() == 6:
        emancipation += timedelta(days=1)
    hol.add(emancipation)
    return hol


def next_business_day(d: date) -> date:
    while d.weekday() >= 5 or d in _holidays(d.year):
        d += timedelta(days=1)
    return d


def due_dates(year: int) -> list:
    """The four federal estimated-tax due dates for tax year `year`."""
    raw = [date(year, 4, 15), date(year, 6, 15), date(year, 9, 15), date(year + 1, 1, 15)]
    return [next_business_day(d) for d in raw]


# ---------------------------------------------------------------- quarterly plan

@dataclass
class PaymentPlan:
    year: int
    needs_payments: bool
    required_annual_payment: float
    full_estimate_payment: float
    safe_harbor_used: str
    per_installment_minimum: float
    per_installment_full: float
    due: list
    set_aside_pct: float
    notes: list = field(default_factory=list)


def plan_payments(result: TaxResult, withholding: float = 0.0, prior_year_tax: float | None = None,
                  prior_year_agi: float | None = None) -> PaymentPlan:
    """How much to pay each quarter to avoid the underpayment penalty (and to avoid a surprise in April)."""
    notes = []
    balance = max(0.0, result.total_tax - withholding)
    full = balance
    cur = EST["current_year_safe_harbor"] * result.total_tax
    required = cur
    used = "90% of this year's tax"
    if prior_year_tax is not None:
        factor = EST["prior_year_safe_harbor"]
        if prior_year_agi is not None and prior_year_agi > EST["high_income_agi"]:
            factor = EST["prior_year_safe_harbor_high_income"]
        elif prior_year_agi is None:
            notes.append("Prior-year AGI not given: assumed under $150,000 (100% rule). Above that it is 110%.")
        prior_req = factor * prior_year_tax
        if prior_req < cur:
            required, used = prior_req, f"{int(factor * 100)}% of last year's tax"
        if prior_year_tax == 0:
            notes.append("Last year's tax was 0: the prior-year rule only applies if last year was a full 12-month year.")
    required_after_wh = max(0.0, required - withholding)
    needs = balance >= EST["min_balance_due_to_require_payments"]
    if not needs:
        notes.append("You expect to owe under $1,000 after withholding: no estimated payments are required.")
    set_aside = (result.total_tax / result.net_profit) if result.net_profit > 0 else 0.0
    return PaymentPlan(
        year=result.year, needs_payments=needs, required_annual_payment=required_after_wh,
        full_estimate_payment=full, safe_harbor_used=used,
        per_installment_minimum=required_after_wh / 4 if needs else 0.0,
        per_installment_full=full / 4 if needs else 0.0,
        due=[d.isoformat() for d in due_dates(result.year)], set_aside_pct=set_aside, notes=notes,
    )
