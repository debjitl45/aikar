"""Expected figures are worked by hand from the FY 2025-26 rates, not from the code."""
import warnings

import pytest

from aikar import IncomeTaxCalculator
from aikar.exceptions import AikarException


def calc(income, age=30, regime="new", deductions=None, **kwargs):
    return IncomeTaxCalculator(income, age, regime, deductions, **kwargs).calculate()


def total(*args, **kwargs):
    return calc(*args, **kwargs)["Total Tax Payable"]


@pytest.mark.parametrize("income, expected", [
    (0, 0),
    (50000, 0),
    (1275000, 0),            # taxable 12L, fully rebated
    (1275010, 10),           # marginal relief: tax limited to the Rs 10 over 12L, plus cess
    (1300000, 26000),        # 25,000 over 12L + 4%
    (2000000, 192400),       # taxable 19.25L: 1,85,000 + 4%
    (2475000, 312000),       # taxable 24L: 3,00,000 + 4%
    (5075000, 1123200),      # taxable exactly 50L: no surcharge
    (5100000, 1149200),      # surcharge limited to (10.80L + 25,000) by marginal relief
    (6000000, 1552980),      # 13,57,500 + 10% + 4%
    (60000000, 22824750),    # surcharge stays at 25% above 5 crore
])
def test_new_regime(income, expected):
    assert total(income) == expected


@pytest.mark.parametrize("income, age, expected", [
    (550000, 30, 0),         # taxable 5L: 12,500 rebated under 87A
    (550010, 30, 13002),     # old regime has no marginal relief above 5L
    (1000000, 30, 106600),
    (1000000, 59, 106600),
    (1000000, 60, 104000),   # senior: nil up to 3L
    (1000000, 79, 104000),
    (1000000, 80, 93600),    # super senior: nil up to 5L
    (6000000, 30, 1827540),  # 15,97,500 + 10% + 4%
    (60050000, 30, 25379250),  # taxable 6 crore: 1,78,12,500 + 37% + 4%
])
def test_old_regime(income, age, expected):
    assert total(income, age, "old") == expected


@pytest.mark.parametrize("regime", ["new", "old"])
@pytest.mark.parametrize("threshold", [5000000, 10000000, 20000000, 50000000])
def test_earning_more_never_leaves_you_with_less(regime, threshold):
    """Marginal relief: crossing a surcharge threshold costs at most the extra income + cess."""
    standard = 75000 if regime == "new" else 50000
    at = total(threshold + standard, regime=regime)
    just_over = total(threshold + standard + 1000, regime=regime)
    assert at < just_over <= at + 1000 * 1.04 + 1


def test_breakdown_adds_up():
    r = calc(1300000)
    assert r["Tax Before Rebate"] == 63750
    assert r["Tax Rebate under 87A"] == 38750
    assert r["Tax After Rebate"] == 25000
    r = calc(1275000)
    assert (r["Tax Before Rebate"], r["Tax Rebate under 87A"], r["Tax After Rebate"]) == (60000, 60000, 0)
    r = calc(550000, regime="old")
    assert (r["Base Tax"], r["Tax Rebate under 87A"], r["Tax After Rebate"]) == (12500, 12500, 0)
    r = calc(6000000)
    assert r["Surcharge"] == 135750
    assert r["Tax After Rebate"] + r["Surcharge"] + r["Cess (4%)"] == r["Total Tax Payable"]


@pytest.mark.parametrize("regime", ["new", "old"])
def test_taxable_income_is_never_negative(regime):
    assert calc(20000, regime=regime)["Taxable Income"] == 0


def old_deductions(deductions, age=30, **kwargs):
    return calc(5000000, age, "old", deductions, **kwargs)["Deductions"]


def test_hra_and_home_loan_reduce_old_regime_tax():
    # The keys shown in the README. Taxable 14.5L - 4L = 10.5L -> 1,27,500 + 4%
    assert total(1500000, regime="old", deductions={"HRA": 200000, "Home Loan": 200000}) == 132600


def test_home_loan_interest_is_capped_at_two_lakh():
    assert old_deductions({"Home Loan": 350000}) == {"24(b)": 200000}


def test_new_regime_only_allows_employer_nps():
    given = {"80C": 150000, "HRA": 200000, "Home Loan": 200000, "80D": 25000, "employer nps": 50000}
    assert calc(1500000, deductions=given)["Deductions"] == {"80CCD(2)": 50000}


@pytest.mark.parametrize("regime, government, expected", [
    ("new", False, 420000),  # 14% of 30L
    ("old", False, 300000),  # 10% for private employers
    ("old", True, 420000),
])
def test_employer_nps_cap_follows_basic_salary(regime, government, expected):
    r = calc(6000000, regime=regime, deductions={"80CCD2": 900000},
             basic_salary=3000000, government_employee=government)
    assert r["Deductions"] == {"80CCD(2)": expected}


@pytest.mark.parametrize("age, parents_senior, expected", [
    (30, False, {"80D": 25000, "80D parents": 25000}),
    (30, True, {"80D": 25000, "80D parents": 50000}),
    (60, True, {"80D": 50000, "80D parents": 50000}),
])
def test_health_insurance_cap_depends_on_age(age, parents_senior, expected):
    claimed = {"80D": 90000, "80D parents": 90000}
    assert old_deductions(claimed, age, parents_are_seniors=parents_senior) == expected


def test_80c_items_share_one_limit():
    assert old_deductions({"PPF": 100000, "elss": 100000}) == {"80C": 150000}
    # Taxable 13L: 2,02,500 + 4%
    assert total(1500000, regime="old", deductions={"80C": 500000}) == 210600


def test_savings_interest_uses_80ttb_for_seniors():
    assert old_deductions({"80TTA": 40000}, age=30) == {"80TTA": 10000}
    assert old_deductions({"80TTA": 40000}, age=60) == {"80TTB": 40000}
    with pytest.warns(UserWarning, match="80TTB"):
        assert old_deductions({"80TTB": 40000}, age=30) == {}


def test_unknown_deduction_is_reported_not_silently_dropped():
    with pytest.warns(UserWarning, match="beauty rebate"):
        assert old_deductions({"beauty rebate": 5000}) == {}


def test_calculate_prints_nothing_and_does_not_warn_on_known_keys(capsys):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        calc(1400000, 29, "new", {"80C": 0, "HRA": 0, "80CCD2": 100000, "Home Loan": 0})
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize("income", [float("nan"), float("inf"), -1, "12L", None])
def test_bad_income_is_rejected(income):
    with pytest.raises(AikarException):
        calc(income)


@pytest.mark.parametrize("deductions", [{"80C": float("nan")}, {"80C": -1}, {"80C": "1L"}, {80: 100}])
def test_bad_deductions_are_rejected(deductions):
    with pytest.raises(AikarException):
        calc(1000000, regime="old", deductions=deductions)


def test_basic_salary_cannot_exceed_income():
    with pytest.raises(AikarException):
        calc(1000000, basic_salary=1000001)
