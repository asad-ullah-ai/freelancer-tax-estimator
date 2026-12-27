import datetime as dt
import pytest

import tax_engine as t


def approx(a, b, tol=0.011):
    return abs(a - b) <= tol


def test_hand_worked_example_2026():
    """$60,000 profit, nothing else. Every number below was worked out by hand on paper."""
    r = t.estimate_tax(2026, 60000)
    assert approx(r.se_net_earnings, 55410.00)          # 60,000 x 0.9235
    assert approx(r.se_tax, 8477.73)                    # 55,410 x 15.3%
    assert approx(r.half_se_tax, 4238.865)
    assert approx(r.agi, 55761.135)
    assert approx(r.taxable_before_qbi, 39661.135)      # minus 16,100
    assert approx(r.qbi_deduction, 7932.227)            # 20% of 39,661.135 (the taxable-income limit bites)
    assert approx(r.taxable_income, 31728.908)
    assert approx(r.income_tax, 3559.47)                # 1,240 + 12% x (31,728.91 - 12,400)
    assert approx(r.total_tax, 12037.20)


@pytest.mark.parametrize("year", [2027])
def test_brackets_reproduce_the_irs_published_table(year):
    """IRS Rev. Proc. 2026-35 prints the cumulative tax at each bracket floor. Our brackets must hit them exactly."""
    d = t.DATA["years"][str(year)]
    for floor, published in zip(d["bracket_floors"], d["irs_published_cumulative_tax_at_floors"]):
        assert approx(t.bracket_tax(floor, year), published, 0.005)


def test_bracket_function_is_continuous_and_increasing():
    for year in t.ALL_YEARS:
        last = -1
        for income in range(0, 800000, 997):
            v = t.bracket_tax(income, year)
            assert v >= last
            last = v


def test_2026_and_2027_numbers_match_the_irs_announcements():
    d26, d27 = t.DATA["years"]["2026"], t.DATA["years"]["2027"]
    assert d26["standard_deduction"] == 16100 and d27["standard_deduction"] == 16600
    assert d26["bracket_floors"][1:] == [12400, 50400, 105700, 201775, 256225, 640600]
    assert d27["bracket_floors"][1:] == [12800, 52025, 109125, 208325, 264550, 661375]
    assert d26["ss_wage_base"] == 184500 and d27["ss_wage_base"] == 192300


def test_under_400_net_earnings_no_se_tax():
    r = t.estimate_tax(2026, 420)          # 420 x 0.9235 = 387.9 < 400
    assert r.se_tax == 0 and any("400" in w for w in r.warnings)
    assert t.estimate_tax(2026, 440).se_tax > 0


def test_social_security_cap_applies_to_se_income():
    r = t.estimate_tax(2026, 250000)       # above the cap, but QBI is out of scope here
    assert approx(r.social_security_tax, 0.124 * 184500)
    assert approx(r.medicare_tax, 0.029 * 250000 * 0.9235)


def test_w2_wages_use_up_the_social_security_cap_first():
    r = t.estimate_tax(2026, 50000, w2_wages=170000)
    room = 184500 - 170000
    assert approx(r.social_security_tax, 0.124 * room)


def test_additional_medicare_tax():
    r = t.estimate_tax(2026, 100000, w2_wages=150000)
    se = 100000 * 0.9235
    assert approx(r.additional_medicare_tax, 0.009 * (150000 + se - 200000))
    assert t.estimate_tax(2026, 50000).additional_medicare_tax == 0


def test_qbi_limited_by_taxable_income_and_by_qbi():
    low = t.estimate_tax(2026, 10000)
    assert low.qbi_deduction <= 0.2 * low.taxable_before_qbi + 1e-9
    big_std = t.estimate_tax(2026, 20000, w2_wages=0)   # taxable before QBI is small
    assert big_std.qbi_deduction == pytest.approx(0.2 * big_std.taxable_before_qbi)
    high_wages = t.estimate_tax(2026, 30000, w2_wages=100000)   # 20% of QBI is the smaller number
    qbi_income = 30000 - high_wages.half_se_tax
    assert high_wages.qbi_deduction == pytest.approx(0.2 * qbi_income)


def test_se_deductions_reduce_agi_and_qbi():
    a = t.estimate_tax(2026, 80000)
    b = t.estimate_tax(2026, 80000, se_deductions=6000)
    assert b.agi == pytest.approx(a.agi - 6000)
    assert b.qbi_deduction == pytest.approx(min(0.2 * (80000 - b.half_se_tax - 6000), 0.2 * b.taxable_before_qbi))
    low_wage = t.estimate_tax(2026, 80000, w2_wages=60000, se_deductions=6000)   # here the QBI base is the smaller number
    assert low_wage.qbi_deduction == pytest.approx(0.2 * (80000 - low_wage.half_se_tax - 6000))
    assert b.total_tax < a.total_tax


def test_above_qbi_threshold_is_flagged_and_not_guessed():
    r = t.estimate_tax(2026, 300000)
    assert r.qbi_deduction == 0 and any("QBI" in w for w in r.warnings)


def test_zero_and_negative_profit():
    assert t.estimate_tax(2026, 0).total_tax == 0
    neg = t.estimate_tax(2026, -5000)
    assert neg.total_tax == 0 and any("negative" in w.lower() for w in neg.warnings)


def test_more_profit_never_means_less_tax():
    last = 0
    for p in range(0, 250000, 1500):
        v = t.estimate_tax(2027, p).total_tax
        assert v >= last - 1e-6
        last = v


def test_unknown_year_and_validation_year_warning():
    with pytest.raises(ValueError):
        t.estimate_tax(2031, 1000)
    assert any("validation" in w for w in t.estimate_tax(2024, 50000).warnings)


def test_due_dates_match_irs_calendar_for_2026():
    assert t.due_dates(2026) == [dt.date(2026, 4, 15), dt.date(2026, 6, 15), dt.date(2026, 9, 15), dt.date(2027, 1, 15)]


def test_due_dates_2027_and_weekend_and_holiday_rolls():
    assert t.due_dates(2027) == [dt.date(2027, 4, 15), dt.date(2027, 6, 15), dt.date(2027, 9, 15), dt.date(2028, 1, 18)]
    # 15 Jan 2028 is a Saturday and Monday 17 Jan is Martin Luther King Jr. Day
    assert dt.date(2028, 1, 15).weekday() == 5
    # 15 Apr 2023 was a Saturday and DC Emancipation Day moved the deadline to the 18th (IRS did exactly this)
    assert t.due_dates(2023)[0] == dt.date(2023, 4, 18)
    # 15 Apr 2022 was a Friday, Emancipation Day observed that day: deadline Monday the 18th
    assert t.due_dates(2022)[0] == dt.date(2022, 4, 18)
