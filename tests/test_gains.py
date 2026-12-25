import pytest

from aikar import (AikarException, CapitalGainsCalculator, Reinvestment, Sale, Trade, match_fifo,
                   sale_gain)


def property_sale(**more):
    return Sale("real estate", "2015-06-01", "2025-06-01", 5000000, 8000000, **more)


@pytest.mark.parametrize("asset, bought, sold, long_term, section, rate", [
    ("equity", "2024-06-01", "2025-06-01", False, "111A", 0.20),  # exactly 12 months is short
    ("equity", "2024-06-01", "2025-06-02", True, "112A", 0.125),
    ("equity", "2023-04-01", "2024-07-22", True, "112A", 0.10),
    ("equity", "2024-05-01", "2024-07-22", False, "111A", 0.15),
    ("unlisted shares", "2023-06-01", "2025-06-02", True, "112", 0.125),
    ("foreign shares", "2023-07-01", "2025-06-02", False, "slab", None),
    ("listed bonds", "2024-06-01", "2025-06-02", True, "112", 0.125),
    ("listed bonds", "2023-04-01", "2024-07-22", True, "112", 0.10),
    ("unlisted bonds", "2015-06-01", "2025-06-02", False, "slab", None),
    ("sgb", "2024-06-01", "2025-06-02", True, "112", 0.125),
    ("debt fund", "2023-04-01", "2026-06-02", False, "slab", None),
    ("debt fund", "2023-03-31", "2025-06-02", True, "112", 0.125),
    ("other fund", "2023-04-01", "2025-03-31", False, "slab", None),
    ("other fund", "2023-04-01", "2025-04-02", True, "112", 0.125),
    ("gold etf", "2024-03-01", "2025-04-02", True, "112", 0.125),
    ("crypto", "2020-01-01", "2025-04-02", True, "115BBH", 0.30),
])
def test_treatment(asset, bought, sold, long_term, section, rate):
    result = sale_gain(Sale(asset, bought, sold, 100, 200)).to_dict()
    assert (result["long_term"], result["section"], result["rate"]) == (long_term, section, rate)


def test_simple_calculator_covers_the_new_assets():
    result = CapitalGainsCalculator("crypto", 1000, "2025-01-01", "2025-06-01").calculate()
    assert result["Total Tax Payable"] == pytest.approx(312)


def test_shares_sold_off_the_exchange():
    long = Sale("equity", "2023-01-01", "2025-06-01", 100, 200, stt_paid=False)
    assert sale_gain(long).rule.section == "112" and sale_gain(long).rule.exempt_limit == 0


class TestCost:
    def test_expenses_and_improvements(self):
        sale = Sale("real estate", "2015-06-01", "2025-06-01", 5000000, 9000000, expenses=100000,
                    improvements=[("2018-05-01", 400000)])
        result = sale_gain(sale)
        assert result.gain == 9000000 - 100000 - 5000000 - 400000
        indexed_cost = 5000000 * 376 / 254 + 400000 * 376 / 280
        assert float(result.indexed_gain) == pytest.approx(8900000 - indexed_cost)

    def test_indexation_is_required_before_july_2024(self):
        result = sale_gain(Sale("gold", "2018-05-01", "2024-07-01", 100000, 200000))
        assert float(result.gain) == pytest.approx(200000 - 100000 * 363 / 280)

    def test_indexation_cannot_create_a_loss(self):
        result = sale_gain(Sale("real estate", "2015-06-01", "2025-06-01", 5000000, 6000000))
        assert (result.gain, result.indexed_gain) == (1000000, 0)

    def test_bought_before_2001_uses_the_first_index(self):
        result = sale_gain(Sale("real estate", "1995-06-01", "2025-06-01", 100000, 1000000))
        assert result.indexed_gain == 1000000 - 376000

    @pytest.mark.parametrize("proceeds, value_2018, gain", [
        (1000, 400, 600),  # value on 31 January 2018 replaces the cost
        (300, 400, 0),  # but not beyond the sale price
        (80, 400, -20),  # and a real loss is still a loss
        (1000, 50, 900),  # and never below the actual cost
        (1000, None, 900)])
    def test_shares_bought_before_february_2018(self, proceeds, value_2018, gain):
        sale = Sale("equity", "2017-05-01", "2025-06-01", 100, proceeds, fair_value_2018=value_2018)
        assert sale_gain(sale).gain == gain

    def test_crypto_expenses_do_not_count(self):
        sale = Sale("crypto", "2025-05-01", "2025-06-01", 100, 200, expenses=10)
        assert sale_gain(sale).gain == 100


class TestReinvestment:
    def test_new_house_for_an_old_house(self):
        result = sale_gain(property_sale(reinvested=Reinvestment("54", 2000000, "2026-01-01")))
        assert (result.gain, result.exemption) == (1000000, 2000000)

    def test_exemption_stops_at_the_gain(self):
        assert sale_gain(property_sale(reinvested=Reinvestment("54", 9000000))).gain == 0

    def test_bonds_are_limited_to_fifty_lakh(self):
        sale = Sale("real estate", "2015-06-01", "2025-06-01", 1000000, 9000000,
                    reinvested=Reinvestment("54EC", 6000000))
        assert sale_gain(sale).gain == 3000000

    def test_house_bought_with_share_money_is_proportionate(self):
        sale = Sale("equity", "2020-01-01", "2025-06-01", 400000, 1000000,
                    reinvested=Reinvestment("54F", 500000))
        assert sale_gain(sale).gain == 300000

    @pytest.mark.parametrize("sale", [
        property_sale(reinvested=Reinvestment("54EC", 100, "2025-12-02")),  # over six months
        property_sale(reinvested=Reinvestment("54", 100, "2024-05-31")),  # over a year before
        Sale("equity", "2020-01-01", "2025-06-01", 1, 2, reinvested=Reinvestment("54", 1)),
        Sale("equity", "2025-05-01", "2025-06-01", 1, 2, reinvested=Reinvestment("54F", 1))])
    def test_rejected(self, sale):
        with pytest.raises(AikarException):
            sale_gain(sale)


class TestGoldBondsAndBuybacks:
    @pytest.mark.parametrize("sold, redemption, original, gain", [
        ("2025-06-01", "early", False, 0), ("2026-06-01", "maturity", True, 0),
        ("2026-06-01", "early", True, 100), ("2026-06-01", "maturity", False, 100),
        ("2025-06-01", None, True, 100)])
    def test_redemption(self, sold, redemption, original, gain):
        sale = Sale("sgb", "2018-06-01", sold, 100, 200, sgb_redemption=redemption,
                    original_subscriber=original)
        assert sale_gain(sale).gain == gain

    @pytest.mark.parametrize("sold, gain, dividend", [
        ("2024-09-30", 0, 0), ("2024-10-01", -100, 200), ("2026-03-31", -100, 200),
        ("2026-04-01", 100, 0)])
    def test_buyback(self, sold, gain, dividend):
        result = sale_gain(Sale("equity", "2020-01-01", sold, 100, 200, buyback=True))
        assert (result.gain, result.dividend) == (gain, dividend)


class TestFifo:
    def test_oldest_first(self):
        matched = match_fifo([
            Trade("A", "sell", "2025-06-01", 15, 3000, charges=30),
            Trade("A", "buy", "2023-01-01", 10, 1000, charges=10),
            Trade("A", "buy", "2025-01-01", 10, 1500)])
        first, second = matched.sales
        assert (first.quantity, first.cost, first.proceeds, first.expenses) == (10, 1010, 2000, 20)
        assert (second.quantity, second.cost, second.proceeds) == (5, 750, 1000)
        assert [(h.quantity, h.cost) for h in matched.holdings] == [(5, 750)]

    def test_same_day_trades_are_intraday(self):
        matched = match_fifo([
            Trade("A", "buy", "2025-01-01", 5, 500), Trade("A", "buy", "2025-06-01", 3, 330),
            Trade("A", "buy", "2025-06-01", 4, 440), Trade("A", "sell", "2025-06-01", 9, 1080)])
        assert matched.intraday_profit == {"2025-26": 7 * 10}
        assert [(s.quantity, s.cost, s.proceeds) for s in matched.sales] == [(2, 200, 240)]

    def test_fund_units_have_no_intraday(self):
        matched = match_fifo([
            Trade("F", "buy", "2025-06-01", 5, 500, asset="equity mutual fund"),
            Trade("F", "sell", "2025-06-01", 5, 510, asset="equity mutual fund")])
        assert matched.intraday_profit == {} and len(matched.sales) == 1

    def test_split_and_bonus(self):
        matched = match_fifo([
            Trade("A", "buy", "2017-01-01", 10, 1000, fair_value_2018=500),
            Trade("A", "split", "2020-01-01", 5), Trade("A", "bonus", "2021-01-01", 50),
            Trade("A", "sell", "2025-06-01", 60, 6000)])
        old, free = matched.sales
        assert (old.quantity, old.cost, old.fair_value_2018) == (50, 1000, 5000)
        assert (free.quantity, free.cost, free.bought_on.year) == (10, 0, 2021)

    def test_uneven_quantities_do_not_leave_fractions(self):
        matched = match_fifo([
            Trade("F", "buy", "2024-01-01", "3.333", 100), Trade("F", "buy", "2024-02-01", "3.333", 100),
            Trade("F", "buy", "2025-06-01", "3.334", 100), Trade("F", "sell", "2025-06-01", 1, 40),
            Trade("F", "sell", "2025-07-01", 9, 400)])
        assert matched.holdings == []

    def test_selling_more_than_held(self):
        with pytest.raises(AikarException, match="only 5 held"):
            match_fifo([Trade("A", "buy", "2025-01-01", 5, 1), Trade("A", "sell", "2025-02-01", 6, 1)])

    def test_sales_in_a_year(self):
        matched = match_fifo([
            Trade("A", "buy", "2023-01-01", 2, 2), Trade("A", "sell", "2025-03-31", 1, 1),
            Trade("A", "sell", "2025-04-01", 1, 1)])
        assert len(matched.sales_in("2025-26")) == len(matched.sales_in("2024-25")) == 1


@pytest.mark.parametrize("make", [
    lambda: Sale("equity", "2025-06-01", "2025-05-01", 1, 1),
    lambda: Sale("equity", "June", "2025-05-01", 1, 1),
    lambda: Sale("equity", "2025-01-01", "2025-05-01", -1, 1),
    lambda: Sale("gold", "2025-01-01", "2025-05-01", 1, 1, buyback=True),
    lambda: Sale("gold", "2025-01-01", "2025-05-01", 1, 1, sgb_redemption="early"),
    lambda: Trade("A", "short", "2025-01-01", 1, 1),
    lambda: Trade("A", "buy", "2025-01-01", 0, 1)])
def test_bad_input(make):
    with pytest.raises(AikarException):
        make()
