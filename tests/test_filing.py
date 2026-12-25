from datetime import date

import pytest

from aikar import (AikarException, Business, ForeignIncome, HouseProperty, Loss, OtherIncome,
                   Payment, Salary, Sale, TaxesPaid, Taxpayer, advance_tax_schedule, compute_tax,
                   settle, suggest_form)


def form(regime="new", year="2025-26", audit=False, **person):
    person.setdefault("age", 30)
    person = Taxpayer(**person)
    return suggest_form(person, compute_tax(person, year, regime), audit)


def share_sale(gain, bought="2023-01-01"):
    return Sale("equity", bought, "2025-08-01", 100, 100 + gain)


SHOP = Business("44AD", digital_receipts=5000000)


@pytest.mark.parametrize("person, expected", [
    (dict(salaries=Salary(1000000)), "ITR-1"),
    (dict(salaries=Salary(1000000), houses=[HouseProperty(), HouseProperty()]), "ITR-1"),
    (dict(sales=share_sale(125000)), "ITR-1"),
    (dict(sales=share_sale(125001)), "ITR-2"),
    (dict(sales=share_sale(100, "2025-06-01")), "ITR-2"),
    (dict(salaries=Salary(5075000)), "ITR-1"),
    (dict(salaries=Salary(5075010)), "ITR-2"),
    (dict(houses=[HouseProperty("let_out", rent=10000)] * 3), "ITR-2"),
    (dict(other=OtherIncome(winnings=1)), "ITR-2"),
    (dict(other=OtherIncome(agricultural=5001)), "ITR-2"),
    (dict(losses=Loss("short_term", "2023-24", 5)), "ITR-2"),
    (dict(foreign=ForeignIncome("US", 1, 1)), "ITR-2"),
    (dict(resident=False), "ITR-2"), (dict(director=True), "ITR-2"),
    (dict(unlisted_shares=True), "ITR-2"),
    (dict(kind="huf", age=None, other=OtherIncome(other=500000)), "ITR-2"),
    (dict(businesses=SHOP), "ITR-4"), (dict(businesses=SHOP, director=True), "ITR-3"),
    (dict(businesses=Business(profit=100)), "ITR-3"),
])
def test_form(person, expected):
    assert form(**person).form == expected


def test_due_dates():
    assert form().due_date == date(2026, 7, 31)
    assert form(businesses=SHOP).due_date == date(2026, 8, 31)
    assert form(businesses=Business(profit=1), audit=True).due_date == date(2026, 10, 31)


def test_old_regime_reminders():
    assert "10-IEA" in form("old", businesses=SHOP).todo[0]
    assert "10-IEA" not in form("old").todo[0]
    assert form().todo == []


class TestSettlement:
    person = Taxpayer(age=30, other=OtherIncome(other=2000000))  # tax 2,08,000
    result = compute_tax(person)

    def test_refund(self):
        settlement = settle(self.person, self.result, TaxesPaid(tds=250004))
        assert (settlement.refund, settlement.balance, settlement.interest) == (42000, 0, 0)

    def test_nothing_paid(self):
        # 234B: 4 months on 2,08,000. 234C on 31,200, 93,600, 1,56,000 (3 months each) and 2,08,000
        settlement = settle(self.person, self.result, filed_on="2026-07-31")
        assert settlement.interest_234b == 8320
        assert settlement.interest_234c == 936 + 2808 + 4680 + 2080
        assert (settlement.interest_234a, settlement.late_fee) == (0, 0)
        assert settlement.balance == 208000 + 8320 + 10504 - 4  # rounded to ten

    def test_late(self):
        # 234A: August to December is 5 months
        settlement = settle(self.person, self.result, filed_on="2026-12-05")
        assert (settlement.interest_234a, settlement.late_fee) == (10400, 5000)
        assert settlement.interest_234b == 208000 * 9 // 100

    def test_late_fee_depends_on_income(self):
        def fee(amount):
            person = Taxpayer(age=30, other=OtherIncome(other=amount))
            return settle(person, compute_tax(person), filed_on="2026-12-05").late_fee
        assert [fee(400000), fee(500000), fee(500010)] == [0, 1000, 5000]

    def test_advance_tax_on_time(self):
        payments = [Payment(31200, "2025-06-15"), Payment(62400, "2025-09-15"),
                    Payment(62400, "2025-12-15"), Payment(52000, "2026-03-15")]
        assert settle(self.person, self.result, TaxesPaid(payments=payments)).total_due == 208000

    def test_small_shortfall_in_early_instalments_is_ignored(self):
        payments = [Payment(24960, "2025-06-15"), Payment(49920, "2025-09-15"),  # 12% and 36%
                    Payment(81120, "2025-12-15"), Payment(52000, "2026-03-15")]
        assert settle(self.person, self.result, TaxesPaid(payments=payments)).interest_234c == 0

    def test_paying_90_percent_avoids_234b(self):
        taxes = TaxesPaid(payments=Payment(187200, "2026-03-31"))
        assert settle(self.person, self.result, taxes).interest_234b == 0

    def test_self_assessment_payment_stops_234b(self):
        taxes = TaxesPaid(payments=Payment(208000, "2026-04-20"))
        assert settle(self.person, self.result, taxes, "2026-07-31").interest_234b == 2080

    def test_tax_on_a_late_gain_is_due_only_afterwards(self):
        # Sold in January: only the last instalment is late, on 1,30,000 (20% of 6,25,000 + cess)
        person = Taxpayer(age=30, other=OtherIncome(other=400000),
                          sales=Sale("equity", "2025-12-01", "2026-01-10", 100, 625100))
        settlement = settle(person, compute_tax(person))
        assert settlement.interest_234c == 1300

    def test_seniors_without_business_pay_no_advance_tax(self):
        senior = Taxpayer(age=60, other=OtherIncome(other=2000000))
        assert settle(senior, compute_tax(senior), filed_on="2026-07-31").interest == 0
        assert advance_tax_schedule(senior, compute_tax(senior)) == []

    def test_presumptive_business_has_one_instalment(self):
        shop = Taxpayer(age=30, businesses=Business("44ADA", digital_receipts=4000000))
        result = compute_tax(shop)
        assert settle(shop, result).interest_234c == 2080
        assert advance_tax_schedule(shop, result) == [
            {"due": date(2026, 3, 15), "pay": 208000, "total_by_then": 208000}]

    def test_schedule(self):
        schedule = advance_tax_schedule(self.person, self.result, tds=108000)
        assert [row["pay"] for row in schedule] == [15000, 30000, 30000, 25000]

    def test_extended_due_date(self):
        assert settle(self.person, self.result, filed_on="2026-09-10",
                      due_date="2026-09-15").late_fee == 0

    def test_old_regime_needs_a_return_on_time(self):
        old = compute_tax(self.person, regime="old")
        settle(self.person, old, filed_on="2026-07-31")
        with pytest.raises(AikarException, match="not available in a late return"):
            settle(self.person, old, filed_on="2026-08-01")

    def test_filing_before_the_year_ends(self):
        with pytest.raises(AikarException, match="after the end"):
            settle(self.person, self.result, filed_on="2026-03-01")
