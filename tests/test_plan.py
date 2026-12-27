import pytest

import tax_engine as t


def test_no_payments_needed_when_balance_under_1000():
    r = t.estimate_tax(2026, 6000)
    plan = t.plan_payments(r)
    assert r.total_tax < 1000 and not plan.needs_payments and plan.per_installment_minimum == 0


def test_current_year_90_percent_rule():
    r = t.estimate_tax(2026, 60000)
    plan = t.plan_payments(r)
    assert plan.needs_payments
    assert plan.required_annual_payment == pytest.approx(0.9 * r.total_tax)
    assert plan.per_installment_minimum == pytest.approx(0.9 * r.total_tax / 4)
    assert plan.per_installment_full == pytest.approx(r.total_tax / 4)
    assert "90%" in plan.safe_harbor_used


def test_prior_year_rule_is_used_when_smaller():
    r = t.estimate_tax(2026, 60000)
    plan = t.plan_payments(r, prior_year_tax=3000, prior_year_agi=40000)
    assert plan.required_annual_payment == pytest.approx(3000)
    assert "100%" in plan.safe_harbor_used


def test_110_percent_rule_for_high_prior_agi():
    r = t.estimate_tax(2026, 60000)
    plan = t.plan_payments(r, prior_year_tax=5000, prior_year_agi=160000)
    assert plan.required_annual_payment == pytest.approx(5500)
    assert "110%" in plan.safe_harbor_used


def test_prior_year_not_used_when_larger_than_90_percent_current():
    r = t.estimate_tax(2026, 60000)
    plan = t.plan_payments(r, prior_year_tax=50000, prior_year_agi=50000)
    assert plan.required_annual_payment == pytest.approx(0.9 * r.total_tax)


def test_withholding_reduces_payments():
    r = t.estimate_tax(2026, 60000, w2_wages=20000)
    a, b = t.plan_payments(r), t.plan_payments(r, withholding=3000)
    assert b.required_annual_payment == pytest.approx(a.required_annual_payment - 3000)
    assert b.per_installment_full == pytest.approx(a.per_installment_full - 750)


def test_prior_year_tax_zero_is_explained():
    r = t.estimate_tax(2026, 60000)
    plan = t.plan_payments(r, prior_year_tax=0, prior_year_agi=10000)
    assert plan.required_annual_payment == 0 and any("full 12-month" in n for n in plan.notes)


def test_set_aside_percentage_is_total_tax_over_profit():
    r = t.estimate_tax(2026, 60000)
    assert t.plan_payments(r).set_aside_pct == pytest.approx(r.total_tax / 60000)
