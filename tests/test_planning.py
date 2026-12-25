import pytest

from aikar import (AikarException, Deductions, Donation, Salary, Taxpayer, break_even_deductions,
                   compare_regimes, compute_tax, hra_exemption, salary_options, savings_tips,
                   take_home, what_if)

PERSON = Taxpayer(age=30, salaries=Salary(2400000, basic=1200000))


@pytest.mark.parametrize("rent, city, year, expected", [
    (240000, "Mumbai", "2025-26", 180000), (600000, "Mumbai", "2025-26", 300000),
    (600000, "Bengaluru", "2025-26", 240000), (600000, "Bengaluru", "2026-27", 300000),
    (50000, "Mumbai", "2025-26", 0)])
def test_hra(rent, city, year, expected):
    assert hra_exemption(600000, 300000, rent, city, year) == expected


def test_what_if():
    rows = what_if(PERSON, "deductions.section_80c", [0, 150000])
    assert [row["old"] - rows[-1]["old"] for row in rows] == [46800, 0]
    assert PERSON.deductions.section_80c == 0  # the original is left alone
    assert what_if(PERSON, "salaries.0.gross", [1275000])[0]["new"] == 0


@pytest.mark.parametrize("path", ["deductions.section_80x", "salaries.3.gross", "nothing"])
def test_what_if_with_a_bad_path(path):
    with pytest.raises(AikarException, match="Nothing to change"):
        what_if(PERSON, path, [1])


def test_tips_use_the_better_regime():
    # New regime is far better, so only employer NPS helps: 14% of basic at 25%, plus cess
    tip, = savings_tips(PERSON)
    assert (tip.amount, tip.saving, tip.regime) == (168000, 43680, "new")


def test_tips_in_the_old_regime():
    person = Taxpayer(age=30, salaries=Salary(2400000, basic=1200000, hra_exempt=600000),
                      deductions=Deductions(section_80c=100000, education_loan_interest=400000))
    tips = savings_tips(person)
    assert tips[0].saving >= tips[-1].saving
    assert any("80C" in tip.action and tip.amount == 50000 for tip in tips)


def test_break_even():
    extra = break_even_deductions(PERSON)
    claims = Deductions(donations=Donation(extra, percent=100, limited=False))
    comparison = compare_regimes(Taxpayer(age=30, salaries=PERSON.salaries, deductions=claims))
    assert abs(comparison.old.total_tax - comparison.new.total_tax) <= 1
    assert break_even_deductions(Taxpayer(age=30, salaries=Salary(500000))) == 0


def test_take_home():
    pay = take_home(1200000, basic_share=0.5, professional_tax=2400)
    assert (pay.employer_pf, pay.employee_pf, pay.gratuity) == (72000, 72000, 28846)
    assert pay.gross_salary == 1200000 - 72000 - 28846
    assert (pay.regime, pay.income_tax) == ("new", 0)
    assert pay.in_hand == pay.gross_salary - 72000 - 2400


@pytest.mark.parametrize("year, contribution", [
    ("2025-26", 21600),  # 1,800 a month
    ("2026-27", 29360)])  # 5 x 1,800 + 960 + 1,400 + 6 x 3,000: the ceiling rose on 17 September
def test_provident_fund_on_the_wage_ceiling(year, contribution):
    assert take_home(1200000, year=year, pf="capped").employee_pf == contribution


def test_employer_contributions_over_7_5_lakh_are_taxed():
    # Basic 50 lakh: PF 6 lakh and NPS 7 lakh, so 5.5 lakh is added to taxable salary
    pay = take_home(10000000, nps_share=0.14, hra_share=0, gratuity=False)
    person = Taxpayer(age=30, salaries=Salary(9400000 + 550000, basic=5000000, employer_nps=700000))
    assert pay.gross_salary == 9400000
    assert pay.income_tax == compute_tax(person).total_tax


def test_options_are_sorted_by_tax():
    taxes = [option.income_tax for option in salary_options(2400000)]
    assert len(taxes) == 6 and taxes == sorted(taxes)


def test_split_must_fit():
    with pytest.raises(AikarException, match="more than the CTC"):
        take_home(1200000, basic_share=0.7)
