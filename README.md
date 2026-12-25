# Aikar

Work out your Indian income tax in Python. Aikar (आयकर, "income tax") tells you:

- how much tax you owe, and whether the **old or new regime** is cheaper
- the tax on **shares, mutual funds, property, gold and crypto** you sold
- which **ITR form** to file, by when, and your **refund or balance**

## Install

```bash
pip install aikar
```

## Your tax in a few lines

```python
from aikar import Salary, Taxpayer, compare_regimes

me = Taxpayer(age=30, salaries=Salary(1500000))
tax = compare_regimes(me)

print(tax.best)           # new
print(tax.new.total_tax)  # 97500
print(tax.old.total_tax)  # 257400
```

Use yearly amounts in rupees. `print(tax.new.explain())` shows how the tax was worked out:

```text
Financial year 2025-26, new regime

Salary                                ₹15,00,000
Less standard deduction                 -₹75,000
Gross total income                    ₹14,25,000
Total income                          ₹14,25,000
Tax at slab rates                        ₹93,750   on ₹14,25,000
Health and education cess (4%)            ₹3,750
Total tax                                ₹97,500
```

## Add your details

Add only what applies to you. Here, rent and a home loan make the old regime cheaper:

```python
from aikar import Deductions, HouseProperty, OtherIncome

me = Taxpayer(
    age=30,
    salaries=Salary(gross=1500000, basic=600000, hra=300000, rent_paid=240000, city="Mumbai"),
    other=OtherIncome(savings_interest=8000, deposit_interest=20000, dividends=5000),
    houses=HouseProperty(loan_interest=200000),
    deductions=Deductions(section_80c=150000, health_insurance=25000),
)
tax = compare_regimes(me)
print(tax.best, tax.saving)  # old 2288
```

## Sold shares, funds, property or crypto?

Give the buy and sell dates and prices. Aikar works out short or long term, the rate and the exemptions.

```python
from aikar import Sale, compute_tax

me = Taxpayer(
    age=30,
    salaries=Salary(1500000),
    sales=[
        Sale("equity", bought_on="2023-01-10", sold_on="2025-08-01", cost=200000, proceeds=400000),
        Sale("gold", bought_on="2025-01-10", sold_on="2025-08-01", cost=50000, proceeds=60000),
    ],
)
result = compute_tax(me, year="2025-26", regime="new")
print(result.total_tax)  # 108810
```

## Which form, and what's left to pay?

```python
from aikar import TaxesPaid, settle, suggest_form

print(suggest_form(me, result).form)  # ITR-2

left = settle(me, result, TaxesPaid(tds=120000))
print(left.refund, left.balance)  # 11190 0
```

## Use it without writing code

Once aikar is installed, you can type these in your terminal:

```bash
# Old or new regime, for a salary of 15 lakh with 1.5 lakh in 80C
aikar tax --salary 1500000 --80c 150000

# Tax and monthly in-hand pay for different ways to split a CTC of 24 lakh
aikar takehome 2400000

# Gains on shares you sold, from the trade file (CSV) you download from your broker
aikar gains my-trades.csv
```

The first one starts with:

```text
New regime: ₹97,500
Old regime: ₹2,10,600
The new regime is cheaper by ₹1,13,100.
```

The trade file must include the purchases, even from earlier years. If your computer can't find `aikar`, type `python -m aikar` instead.

## More you can do

| I want to | Use |
|---|---|
| Import trades from my broker | `read_trades("trades.csv")` |
| Import mutual funds from CAMS or KFintech | `trades_from_cas("cas.json")` |
| Get ideas to save tax | `savings_tips(me)` |
| See what happens if I invest more | `what_if(me, "deductions.section_80c", [0, 150000])` |
| Find my in-hand salary from CTC | `take_home(2400000)` |
| Work out my HRA exemption | `hra_exemption(600000, 300000, 240000, "Mumbai")` |
| See advance tax dates and amounts | `advance_tax_schedule(me, result)` |

The [guide](https://github.com/debjitl45/aikar/blob/main/docs/guide.md) explains each of these, plus business income, losses, NRIs, HUFs and the ITR-1 file. It also lists what isn't covered yet. See the [changelog](https://github.com/debjitl45/aikar/blob/main/CHANGELOG.md) for what's new.

Aikar covers financial years 2024-25, 2025-26 and 2026-27. It is not tax advice: check your return on the [income tax portal](https://www.incometax.gov.in) before you file.
