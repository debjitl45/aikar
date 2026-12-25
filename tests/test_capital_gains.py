import pytest

from aikar import CapitalGainsCalculator
from aikar.exceptions import AikarException


def calc(*args, **kwargs):
    return CapitalGainsCalculator(*args, **kwargs).calculate()


@pytest.mark.parametrize("asset", ["equity", "equity mutual fund"])
@pytest.mark.parametrize("bought, sold, rate, taxable", [
    ("01/05/2025", "01/03/2026", 0.20, 300000),   # short term
    ("01/05/2023", "01/06/2025", 0.125, 175000),  # long term, 1.25L exempt
    ("01/01/2024", "22/07/2024", 0.15, 300000),   # last day of the old short-term rate
    ("01/01/2024", "23/07/2024", 0.20, 300000),
    ("01/01/2022", "22/07/2024", 0.10, 175000),   # old rate, but 1.25L covers all of FY 2024-25
    ("01/01/2022", "31/03/2024", 0.10, 200000),   # 1L exempt up to FY 2023-24
])
def test_equity(asset, bought, sold, rate, taxable):
    r = calc(asset, 300000, bought, sold)
    assert (r["Tax Rate"], r["Taxable Amount"]) == (rate, taxable)
    assert r["Tax Payable"] == pytest.approx(taxable * rate)


def test_cess_is_added():
    r = calc("equity", 200000, "01/05/2023", "01/06/2025")
    assert (r["Tax Payable"], r["Cess (4%)"], r["Total Tax Payable"]) == (9375, 375, 9750)


SLAB = [
    ("gold", "01/01/2025", "01/06/2025"),
    ("gold", "01/06/2023", "01/06/2025"),          # exactly 24 months is still short term
    ("real estate", "01/01/2025", "01/06/2025"),
    ("gold etf", "01/05/2025", "01/03/2026"),
    ("gold etf", "01/05/2023", "31/03/2025"),      # section 50AA until this date
    ("debt fund", "01/04/2023", "01/06/2028"),     # section 50AA however long it is held
    ("debt", "01/05/2023", "01/06/2028"),
    ("debt fund", "31/03/2023", "01/09/2024"),     # older units, held under 24 months
    ("gold", "01/01/2022", "22/07/2024"),          # needed 36 months before 23 July 2024
]


@pytest.mark.parametrize("asset, bought, sold", SLAB)
def test_slab_rate_gains(asset, bought, sold):
    r = calc(asset, 100000, bought, sold)
    assert (r["Tax Rate"], r["Tax Payable"], r["Total Tax Payable"]) == (None, None, None)
    assert "slab" in r["Note"]
    r = calc(asset, 100000, bought, sold, slab_rate=0.30)
    assert (r["Tax Rate"], r["Total Tax Payable"], r["Note"]) == (0.30, 31200, None)


@pytest.mark.parametrize("asset, bought, sold, rate", [
    ("gold", "01/01/2023", "01/06/2025", 0.125),
    ("gold", "01/01/2022", "01/06/2025", 0.125),
    ("gold etf", "01/05/2023", "01/04/2025", 0.125),
    ("gold etf", "01/05/2025", "01/06/2026", 0.125),
    ("gold etf", "01/03/2023", "01/08/2024", 0.125),  # bought before section 50AA
    ("debt fund", "31/03/2023", "01/06/2025", 0.125),
    ("real estate", "01/05/2010", "01/06/2025", 0.125),
    ("real estate", "01/05/2010", "22/07/2024", 0.20),
    ("gold", "01/01/2020", "22/07/2024", 0.20),
])
def test_long_term_non_equity_has_no_exemption(asset, bought, sold, rate):
    r = calc(asset, 125000, bought, sold)
    assert (r["Tax Rate"], r["Taxable Amount"]) == (rate, 125000)


def test_indexation_is_flagged_where_it_matters():
    assert "indexation" in calc("real estate", 1000, "01/05/2010", "22/07/2024")["Note"]
    assert "indexation" in calc("real estate", 1000, "01/05/2010", "01/06/2025")["Note"]
    assert calc("real estate", 1000, "01/08/2024", "01/09/2026")["Note"] is None


@pytest.mark.parametrize("bought, sold, rate", [
    ("15/02/2024", "15/02/2025", 0.20),   # 366 days
    ("15/02/2024", "16/02/2025", 0.125),
    ("15/02/2025", "15/02/2026", 0.20),   # 365 days, same answer
    ("15/02/2025", "16/02/2026", 0.125),
    ("29/02/2024", "28/02/2025", 0.20),
    ("29/02/2024", "01/03/2025", 0.125),
])
def test_holding_period_counts_months_not_days(bought, sold, rate):
    assert calc("equity", 200000, bought, sold)["Tax Rate"] == rate


@pytest.mark.parametrize("args, kwargs", [
    (("equity", float("nan"), "01/01/2024", "01/01/2025"), {}),
    (("equity", "1L", "01/01/2024", "01/01/2025"), {}),
    (("equity", -1, "01/01/2024", "01/01/2025"), {}),
    (("equity", 100, "01/01/2025", "01/01/2024"), {}),
    (("equity", 100, "01/01/2016", "31/03/2018"), {}),   # before the rules modelled here
    (("stamps", 100, "01/01/2024", "01/01/2025"), {}),
    (("gold", 100, "01/01/2025", "01/06/2025"), {"slab_rate": 30}),
])
def test_bad_input_is_rejected(args, kwargs):
    with pytest.raises(AikarException):
        calc(*args, **kwargs)
