"""Command line: python estimate.py --year 2027 --profit 60000 [--w2 0] [--se-deductions 0] [--withholding 0] [--prior-tax N --prior-agi N]"""
import argparse

import tax_engine as t

ap = argparse.ArgumentParser()
ap.add_argument("--year", type=int, default=2027)
ap.add_argument("--profit", type=float, required=True, help="expected net profit (income minus business expenses)")
ap.add_argument("--w2", type=float, default=0.0)
ap.add_argument("--se-deductions", type=float, default=0.0)
ap.add_argument("--withholding", type=float, default=0.0)
ap.add_argument("--prior-tax", type=float)
ap.add_argument("--prior-agi", type=float)
a = ap.parse_args()

r = t.estimate_tax(a.year, a.profit, a.w2, a.se_deductions)
p = t.plan_payments(r, a.withholding, a.prior_tax, a.prior_agi)
print(f"Tax year {a.year} (single, federal only, estimate)")
for label, v in [("Self-employment tax", r.se_tax), ("Income tax", r.income_tax), ("Additional Medicare tax", r.additional_medicare_tax), ("TOTAL", r.total_tax)]:
    print(f"  {label:26s} ${v:>10,.2f}")
print(f"  Share of profit to set aside: {p.set_aside_pct:.1%}")
if p.needs_payments:
    print(f"  Quarterly: at least ${p.per_installment_minimum:,.0f} ({p.safe_harbor_used}); ${p.per_installment_full:,.0f} to owe nothing in April")
    print("  Due:", ", ".join(p.due))
for w in r.warnings + p.notes:
    print("  !", w)
