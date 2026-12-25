"""Expected values are worked out by hand from the rates, as shown in the comments."""
import json

import pytest

from aikar import (AikarException, Business, Deductions, Donation, ForeignIncome, HouseProperty,
                   IncomeTaxCalculator, Loss, OtherIncome, Salary, Sale, Taxpayer, compare_regimes,
                   compute_tax, format_inr)

NEW, OLD = "new", "old"


def tax(regime=NEW, year="2025-26", **person):
    person.setdefault("age", 30)
    return compute_tax(Taxpayer(**person), year, regime)


def other(amount, **more):
    return OtherIncome(other=amount, **more)


def equity(gain, long=True, **more):
    bought = "2023-01-01" if long else "2025-06-01"
    proceeds, cost = (100 + gain, 100) if gain >= 0 else (100, 100 - gain)
    return Sale("equity", bought, "2025-10-01", cost, proceeds, **more)


def gold(gain, long=False):
    bought = "2020-01-01" if long else "2025-06-01"
    proceeds, cost = (100 + gain, 100) if gain >= 0 else (100, 100 - gain)
    return Sale("gold", bought, "2025-10-01", cost, proceeds)


@pytest.mark.parametrize("year, regime, salary, expected", [
    ("2025-26", NEW, 1275000, 0),
    ("2025-26", NEW, 1285000, 10400),  # relief: income over 12 lakh is 10,000; plus cess
    ("2025-26", NEW, 2475000, 312000),  # 20+40+60+80+100 thousand, plus cess
    ("2026-27", NEW, 2475000, 312000),
    ("2024-25", NEW, 775000, 0),
    ("2024-25", NEW, 785000, 10400),
    ("2024-25", NEW, 1575000, 145600),  # 20+30+30+60 thousand, plus cess
    ("2025-26", OLD, 550000, 0),
    ("2025-26", OLD, 1550000, 273000),  # 12,500 + 1,00,000 + 1,50,000, plus cess
])
def test_salary_only(year, regime, salary, expected):
    assert tax(regime, year, salaries=Salary(salary)).total_tax == expected


@pytest.mark.parametrize("regime", [NEW, OLD])
@pytest.mark.parametrize("age", [30, 60, 80])
def test_agrees_with_the_simple_calculator(regime, age):
    for income in list(range(0, 3000000, 41230)) + list(range(4900000, 60000000, 377770)):
        simple = IncomeTaxCalculator(income, age, regime).calculate()["Total Tax Payable"]
        assert abs(tax(regime, age=age, salaries=Salary(income)).total_tax - simple) <= 1


def test_total_income_is_rounded_to_ten():
    assert tax(other=other(1300004)).total_income == 1300000
    assert tax(other=other(1300005)).total_income == 1300010


class TestSalary:
    def test_old_regime_exemptions(self):
        # HRA: least of 3,00,000, 50% of 6,00,000 and 2,40,000 - 60,000
        result = tax(OLD, salaries=Salary(1500000, basic=600000, hra=300000, rent_paid=240000,
                                          city="Mumbai", lta_exempt=20000, professional_tax=2500))
        assert result.heads["salary"] == 1500000 - 180000 - 20000 - 50000 - 2500

    def test_only_common_exemptions_in_new_regime(self):
        result = tax(NEW, salaries=Salary(1500000, basic=600000, hra=300000, rent_paid=240000,
                                          exempt_allowances=100000, professional_tax=2500))
        assert result.heads["salary"] == 1500000 - 100000 - 75000

    def test_standard_deduction_is_given_once_for_two_jobs(self):
        assert tax(salaries=[Salary(700000), Salary(800000)]).heads["salary"] == 1425000

    @pytest.mark.parametrize("regime, government, allowed", [
        (NEW, False, 84000), (OLD, False, 60000), (OLD, True, 84000)])
    def test_employer_nps_limit(self, regime, government, allowed):
        salary = Salary(1500000, basic=600000, employer_nps=100000, government=government)
        assert tax(regime, salaries=salary).deductions["80CCD(2)"] == allowed

    def test_parts_must_fit_in_gross(self):
        with pytest.raises(AikarException, match="must include"):
            Salary(500000, basic=400000, hra=200000)


class TestHouseProperty:
    def test_let_out(self):
        house = HouseProperty("let_out", rent=300000, municipal_taxes=20000, loan_interest=50000)
        assert tax(houses=house).heads["house_property"] == 280000 * 0.7 - 50000

    def test_co_owner_is_taxed_on_their_share(self):
        house = HouseProperty("let_out", rent=300000, loan_interest=10000, share=0.5)
        assert tax(houses=house).heads["house_property"] == 150000 * 0.7 - 10000

    def test_self_occupied_interest_counts_only_in_old_regime(self):
        houses = [HouseProperty(loan_interest=150000), HouseProperty(loan_interest=150000)]
        assert tax(OLD, houses=houses).heads["house_property"] == -200000  # one shared limit
        assert tax(NEW, houses=houses).heads["house_property"] == 0

    def test_old_regime_uses_two_lakh_of_loss_and_carries_the_rest(self):
        result = tax(OLD, salaries=Salary(1050000),
                     houses=HouseProperty("let_out", rent=100000, loan_interest=370000))
        assert result.gross_total_income == 800000
        assert [(loss.kind, loss.amount) for loss in result.losses_carried_forward] == [
            ("house_property", 100000)]

    def test_new_regime_does_not_use_the_loss(self):
        result = tax(NEW, salaries=Salary(1075000),
                     houses=HouseProperty("let_out", rent=100000, loan_interest=170000))
        assert result.gross_total_income == 1000000
        assert any("house property loss" in text for text in result.assumptions)

    def test_only_two_self_occupied_houses(self):
        with pytest.raises(AikarException, match="Only two"):
            tax(houses=[HouseProperty()] * 3)


class TestBusiness:
    def test_presumptive_business(self):
        shop = Business("44AD", digital_receipts=10000000, cash_receipts=1000000)
        assert tax(businesses=shop).heads["business"] == 680000  # 6% and 8%

    def test_presumptive_profession(self):
        assert tax(businesses=Business("44ADA", digital_receipts=6000000)).heads["business"] == 3000000

    def test_declared_profit_wins_if_higher(self):
        design = Business("44ADA", digital_receipts=2000000, profit=1500000)
        assert tax(businesses=design).heads["business"] == 1500000

    @pytest.mark.parametrize("business", [
        Business("44AD", digital_receipts=15000000, cash_receipts=6000000),
        Business("44ADA", digital_receipts=4500000, cash_receipts=600000),
        Business("44AD", digital_receipts=30000001),
    ])
    def test_receipts_over_the_limit(self, business):
        with pytest.raises(AikarException, match="over the section"):
            tax(businesses=business)

    def test_business_loss_cannot_reduce_salary(self):
        result = tax(salaries=Salary(1075000), businesses=Business(profit=-300000),
                     other=other(100000))
        assert result.gross_total_income == 1000000
        assert result.losses_carried_forward[0].amount == 200000

    def test_speculative_loss_only_reduces_speculative_profit(self):
        result = tax(businesses=[Business(profit=500000), Business("speculative", profit=-50000)])
        assert result.gross_total_income == 500000
        assert result.losses_carried_forward[0].kind == "speculative"

    def test_business_loss_can_reduce_speculative_profit(self):
        result = tax(businesses=[Business(profit=-50000), Business("speculative", profit=80000)])
        assert result.gross_total_income == 30000


class TestOtherSources:
    @pytest.mark.parametrize("regime, taxed", [(NEW, 95000), (OLD, 105000)])
    def test_family_pension(self, regime, taxed):
        assert tax(regime, other=OtherIncome(family_pension=120000)).heads["other"] == taxed

    @pytest.mark.parametrize("year, taxed", [("2025-26", 80000), ("2026-27", 100000)])
    def test_interest_on_money_borrowed_for_shares(self, year, taxed):
        income = OtherIncome(dividends=100000, dividend_interest=50000)
        assert tax(year=year, other=income).heads["other"] == taxed

    def test_winnings_are_taxed_from_the_first_rupee(self):
        assert tax(other=OtherIncome(winnings=100000)).total_tax == 31200

    def test_agricultural_income_raises_the_rate(self):
        # Tax on 12 lakh (1,72,500) less tax on 4.5 lakh (10,000), plus cess
        assert tax(OLD, other=other(1000000, agricultural=200000)).total_tax == 169000
        assert tax(OLD, other=other(1000000, agricultural=5000)).total_tax == 117000


class TestSpecialRates:
    def test_unused_basic_exemption_reduces_gains_of_residents(self):
        assert tax(NEW, sales=equity(500000, long=False)).total_tax == 20800  # 20% of 1 lakh
        # Old regime: 20% of 2.5 lakh less the 12,500 rebate
        assert tax(OLD, sales=equity(500000, long=False)).total_tax == 39000
        assert tax(NEW, resident=False, sales=equity(500000, long=False)).total_tax == 104000

    def test_old_regime_rebate_does_not_cover_long_term_gains_on_shares(self):
        # 4 lakh less 2.5 lakh basic exemption less 1.25 lakh, at 12.5%
        assert tax(OLD, sales=equity(400000)).total_tax == 3250

    def test_new_regime_rebate_covers_only_slab_tax(self):
        # 12 lakh of other income and 1 lakh of short-term gains: over the limit by 1 lakh
        result = tax(other=other(1200000), sales=equity(100000, long=False))
        assert (result.rebate, result.total_tax) == (0, 83200)

    def test_tax_free_share_gains_do_not_cost_the_rebate(self):
        assert tax(other=other(1200000), sales=equity(100000)).total_tax == 0

    def test_other_forms_count_all_gains_towards_the_rebate_limit(self):
        # 10,73,000 at slab rates is 47,300. ITR-2 (gains over 1.25 lakh): total income is 12,63,000
        result = tax(other=other(1073000), sales=equity(190000))
        assert (result.rebate, result.total_tax) == (0, 57642)
        # ITR-2 for another reason, with the same tax-free gains that leave ITR-1 users the rebate
        person = dict(other=other(1150000), sales=equity(100000))
        assert tax(**person).total_tax == 0
        assert tax(director=True, **person).total_tax == 52000  # relief: 50,000 over 12 lakh, + cess

    def test_crypto_losses_are_ignored(self):
        def crypto(cost, proceeds):
            return Sale("crypto", "2025-05-01", "2025-06-01", cost, proceeds, expenses=500)
        result = tax(sales=[crypto(100000, 200000), crypto(100000, 50000)])
        assert result.total_tax == 31200
        assert result.losses_carried_forward == []

    def test_property_uses_the_cheaper_of_two_methods(self):
        # Gain 30 lakh; indexed cost 50 lakh x 376/254. Both reduced by the 4 lakh basic exemption.
        # 12.5% of 26 lakh = 3,25,000; 20% of 1,98,425 = 39,685, plus cess
        flat = Sale("real estate", "2015-06-01", "2025-06-01", 5000000, 8000000)
        assert tax(sales=flat).total_tax == 41272
        # Non-residents cannot choose indexation: 12.5% of 30 lakh, plus cess
        assert tax(resident=False, sales=flat).total_tax == 390000

    def test_dividends_of_a_non_resident(self):
        assert tax(resident=False, other=OtherIncome(dividends=100000)).total_tax == 20800

    def test_buyback_as_dividend_and_loss(self):
        result = tax(sales=[equity(-50000, buyback=True), gold(80000)])
        # Proceeds of 100 are a dividend; the whole cost of 50,100 is a loss
        assert result.heads["other"] == 100
        assert result.heads["capital_gains"] == 80000 - 50100

    def test_sale_from_another_year(self):
        with pytest.raises(AikarException, match="not in 2024-25"):
            tax(year="2024-25", sales=equity(100))


class TestLosses:
    def test_short_term_loss_goes_where_it_saves_most(self):
        # Slab-rate gains are free under the rebate, so the loss should reduce the 20% gains
        result = tax(other=other(500000), sales=[
            equity(100000, long=False), gold(100000), gold(-100000)])
        assert result.total_tax == 0

    def test_long_term_loss_cannot_reduce_short_term_gains(self):
        result = tax(sales=[gold(100000), gold(-40000, long=True)])
        assert result.gross_total_income == 100000
        assert [(loss.kind, loss.amount) for loss in result.losses_carried_forward] == [
            ("long_term", 40000)]

    def test_earlier_losses_oldest_first_and_expiry(self):
        result = tax(sales=equity(300000), losses=[
            Loss("long_term", "2023-24", 50000), Loss("short_term", "2017-18", 280000),
            Loss("long_term", "2016-17", 999), Loss("speculative", "2020-21", 777)])
        assert result.gross_total_income == 0
        assert [(loss.year, loss.amount) for loss in result.losses_carried_forward] == [
            ("2023-24", 30000)]
        assert sum("too old" in text for text in result.assumptions) == 2

    def test_loss_in_its_last_year_is_not_carried_further(self):
        result = tax(losses=[Loss("long_term", "2017-18", 500), Loss("long_term", "2018-19", 700)])
        assert [loss.year for loss in result.losses_carried_forward] == ["2018-19"]

    def test_earlier_house_property_loss_needs_house_property_income(self):
        result = tax(OLD, other=other(100000), losses=Loss("house_property", "2023-24", 90000),
                     houses=HouseProperty("let_out", rent=100000))
        assert result.gross_total_income == 100000
        assert result.losses_carried_forward[0].amount == 20000

    def test_bad_year(self):
        with pytest.raises(AikarException, match="financial year"):
            Loss("short_term", "2023-2024", 1)


class TestSurcharge:
    def test_rate_on_gains_is_capped(self):
        # Other income of 1 crore, so 15% on everything although the total is 6 crore:
        # (25,80,000 + 12.5% of 4,98,75,000) x 1.15 x 1.04
        result = tax(other=other(10000000), sales=equity(50000000))
        assert result.total_tax == 10541993

    def test_other_income_over_two_crore(self):
        # 85,80,000 x 1.25 + 12,34,375 x 1.15, plus cess
        assert tax(other=other(30000000), sales=equity(10000000)).total_tax == 12630313

    def test_dividends_are_capped_too(self):
        # 5 crore, half of it dividends: 1,45,80,000 of tax split evenly between 25% and 15%
        result = tax(other=other(25000000, dividends=25000000))
        assert result.surcharge == 14580000 * 0.2

    def test_old_regime_highest_rate(self):
        assert tax(OLD, other=other(60000000)).total_tax == 25379250

    @pytest.mark.parametrize("regime", [NEW, OLD])
    @pytest.mark.parametrize("threshold", [5000000, 10000000, 20000000, 50000000])
    @pytest.mark.parametrize("gains", [0, 3000000])
    def test_crossing_a_threshold_costs_no_more_than_the_income(self, regime, threshold, gains):
        # The two higher thresholds ignore gains
        base = threshold - gains if threshold < 20000000 else threshold
        sales = equity(gains) if gains else []
        at = tax(regime, other=other(base), sales=sales).total_tax
        above = tax(regime, other=other(base + 10000), sales=sales).total_tax
        assert at < above <= at + 10000 * 1.04 + 1


    def test_relief_with_crypto_and_dividends(self):
        # Crypto just over 2 crore: the higher rate on it cannot cost more than the 10,000 extra
        def total(crypto):
            sale = Sale("crypto", "2025-05-01", "2025-06-01", 0, crypto)
            return tax(other=OtherIncome(dividends=10000000), sales=sale).total_tax
        assert total(20000000) < total(20010000) <= total(20000000) + 10000 * 1.04 + 1


class TestDeductions:
    def allowed(self, claims, regime=OLD, **person):
        person.setdefault("other", other(1000000))
        return tax(regime, deductions=claims, **person).deductions

    def test_limits(self):
        assert self.allowed(Deductions(
            section_80c=200000, nps_80ccd1b=60000, health_insurance=40000,
            parents_health_insurance=60000, parents_are_seniors=True, disabled_dependent="normal",
            own_disability="severe", disease_treatment=50000, education_loan_interest=70000)) == {
            "80C": 150000, "80D": 75000, "80DD": 75000, "80DDB": 40000, "80U": 125000,
            "80CCD(1B)": 50000, "80E": 70000}

    def test_new_regime_ignores_them(self):
        assert self.allowed(Deductions(section_80c=150000), NEW) == {}

    def test_interest(self):
        interest = OtherIncome(savings_interest=15000, deposit_interest=60000)
        assert self.allowed(Deductions(), other=interest) == {"80TTA": 10000}
        assert self.allowed(Deductions(), other=interest, age=60) == {"80TTB": 50000}
        assert self.allowed(Deductions(), other=interest, age=60, resident=False) == {"80TTA": 10000}

    def test_donations(self):
        # Limit is 10% of 10 lakh, used by the 100% donation first: 60,000 + 40,000 / 2
        assert self.allowed(Deductions(donations=[
            Donation(60000, 100), Donation(80000, 50), Donation(10000, 50, limited=False),
            Donation(5000, 100, limited=False), Donation(3000, cash=True)])) == {
            "80G": 60000 + 20000 + 5000 + 5000}

    @pytest.mark.parametrize("rent, allowed", [
        (300000, 60000), (130000, 30000), (90000, None)])
    def test_rent_without_hra(self, rent, allowed):
        assert self.allowed(Deductions(rent_80gg=rent)).get("80GG") == allowed

    def test_no_rent_deduction_with_hra(self):
        salary = Salary(1000000, basic=500000, hra=100000)
        assert "80GG" not in self.allowed(Deductions(rent_80gg=300000), salaries=salary)

    def test_cannot_reduce_special_rate_gains(self):
        result = tax(OLD, other=other(100000), sales=equity(900000),
                     deductions=Deductions(section_80c=150000))
        assert result.deductions == {"80C": 100000}
        assert result.total_income == 900000

    def test_own_nps_shares_the_80c_limit(self):
        salary = Salary(1000000, basic=500000)
        assert self.allowed(Deductions(section_80c=50000, nps_80ccd1=90000), salaries=salary,
                            other=OtherIncome())["80C"] == 100000  # own NPS up to 10% of basic


class TestTaxpayers:
    def test_huf(self):
        family = dict(kind="huf", age=None, other=other(1000000))
        assert tax(NEW, **family).total_tax == 41600  # no rebate
        assert tax(OLD, **family).total_tax == 117000
        with pytest.raises(AikarException, match="cannot have salary"):
            Taxpayer(kind="huf", salaries=Salary(1))

    def test_non_resident_gets_no_rebate_or_senior_slab(self):
        assert tax(NEW, resident=False, other=other(1000000)).total_tax == 41600
        assert tax(OLD, age=80, resident=False, other=other(1000000)).total_tax == 117000

    @pytest.mark.parametrize("born, age", [
        ("1966-04-01", 60), ("1966-04-02", 59), ("1946-01-01", 80)])
    def test_age_at_the_end_of_the_year(self, born, age):
        assert Taxpayer(date_of_birth=born).age_in("2025-26") == age

    def test_foreign_tax_credit(self):
        # Tax on 20 lakh is 2,08,000, so the average rate is 10.4%
        person = dict(other=other(2000000), foreign=ForeignIncome("US", 500000, 200000))
        assert tax(**person).foreign_tax_credit == 52000
        assert tax(**person).total_tax == 156000
        assert tax(resident=False, **person).foreign_tax_credit == 0

    @pytest.mark.parametrize("bad", [
        {}, {"age": -1}, {"age": "30"}, {"age": 30, "kind": "company"}, {"age": 30, "sales": [1]}])
    def test_bad_input(self, bad):
        with pytest.raises(AikarException):
            Taxpayer(**bad)


class TestOutput:
    person = Taxpayer(age=30, salaries=Salary(1500000), houses=HouseProperty(loan_interest=100000),
                      sales=[equity(300000), equity(-20000, long=False)],
                      deductions=Deductions(section_80c=150000))

    def test_comparison(self):
        comparison = compare_regimes(self.person)
        assert comparison.best == "new"
        assert comparison.saving == comparison.old.total_tax - comparison.new.total_tax > 0

    def test_a_tie_goes_to_the_default_regime(self):
        assert compare_regimes(Taxpayer(age=30)).best == "new"

    def test_can_be_saved_as_json(self):
        data = json.loads(json.dumps(compare_regimes(self.person).to_dict()))
        assert data["new"]["total_tax"] == compute_tax(self.person).total_tax

    def test_explanation_adds_up(self):
        result = compute_tax(self.person, regime="old")
        amounts = {step.label: step.amount for step in result.steps}
        assert amounts["Total income"] == amounts["Gross total income"] + amounts["Less 80C"]
        assert "Total tax" in result.explain()

    def test_from_dict(self):
        built = Taxpayer.from_dict({
            "age": 30, "salaries": {"gross": "1500000"}, "houses": [{"loan_interest": 100000}],
            "deductions": {"section_80c": 150000}})
        assert built.salaries[0].gross == 1500000
        with pytest.raises(AikarException, match="Did you mean 'salaries'"):
            Taxpayer.from_dict({"age": 30, "salary": {}})

    @pytest.mark.parametrize("amount, text", [
        (0, "₹0"), (999, "₹999"), (100000, "₹1,00,000"), (-12345678, "-₹1,23,45,678")])
    def test_format(self, amount, text):
        assert format_inr(amount) == text

    def test_unknown_year_or_regime(self):
        with pytest.raises(AikarException, match="not supported"):
            compute_tax(self.person, "2019-20")
        with pytest.raises(AikarException, match="must be one of"):
            compute_tax(self.person, regime="best")
