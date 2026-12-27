"""Cross-check the tax engine against an independent open-source calculator (tenforty / OpenTaxSolver).

It runs random single-filer profiles for the years tenforty supports and compares each part of the result.
This checks the FORMULAS (SE tax, Social Security cap with W-2 wages, QBI, brackets). The 2026 and 2027
NUMBERS are checked separately in tests/ against the IRS tables.

Two known, explained differences (both measured here, not assumed):
  1. Under $100,000 of taxable income the IRS Tax Table rounds to $50 steps, so a formula differs by up to ~$6.
  2. tenforty does not reduce QBI by self-employed health insurance / retirement deductions. The IRS rule
     (Treas. Reg. 1.199A-3(b)(1)(vi)) does, and so does this engine. We prove that is the ONLY gap by
     rebuilding tenforty's QBI from our own numbers without that reduction.

    pip install tenforty
    python eval_engine.py            # 400 profiles per year
"""
import argparse
import random

import tax_engine as t


def run(year: int, n: int, seed: int = 11) -> dict:
    from tenforty import evaluate_return

    rng = random.Random(seed + year)
    out = {"year": year, "profiles": 0, "se_tax_max_diff": 0.0, "qbi_max_diff_no_deductions": 0.0,
           "income_tax_max_diff_taxable_100k_plus": 0.0, "income_tax_max_diff_under_100k": 0.0,
           "with_deductions": 0, "with_deductions_qbi_gap_fully_explained": 0}
    for _ in range(n):
        profit = round(rng.choice([rng.uniform(500, 40000), rng.uniform(40000, 120000), rng.uniform(120000, 190000)]), 2)
        w2 = round(rng.choice([0, 0, rng.uniform(5000, 60000)]), 2)
        sed = round(rng.choice([0, rng.uniform(500, 6000)]), 2)
        mine = t.estimate_tax(year, profit, w2, sed)
        if any("QBI threshold" in w for w in mine.warnings):
            continue  # outside this tool's scope
        theirs = evaluate_return(year=year, filing_status="Single", self_employment_income=profit, w2_income=w2,
                                 schedule_1_income=-sed if sed else 0.0, standard_or_itemized="Standard")
        out["profiles"] += 1
        out["se_tax_max_diff"] = max(out["se_tax_max_diff"], abs(mine.se_tax - theirs.federal_se_tax))
        their_qbi = theirs.federal_qbi_deduction or 0.0
        if sed == 0:
            out["qbi_max_diff_no_deductions"] = max(out["qbi_max_diff_no_deductions"], abs(mine.qbi_deduction - their_qbi))
            key = "income_tax_max_diff_taxable_100k_plus" if mine.taxable_income >= 100000 else "income_tax_max_diff_under_100k"
            out[key] = max(out[key], abs(mine.income_tax - theirs.federal_income_tax))
        else:
            out["with_deductions"] += 1
            rebuilt = min(0.20 * max(0.0, profit - mine.half_se_tax), 0.20 * mine.taxable_before_qbi)
            if abs(rebuilt - their_qbi) < 0.02:
                out["with_deductions_qbi_gap_fully_explained"] += 1
    return {k: (round(v, 2) if isinstance(v, float) else v) for k, v in out.items()}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--years", type=int, nargs="*", default=[2024, 2025])
    a = ap.parse_args()
    for y in a.years:
        print(run(y, a.n))
