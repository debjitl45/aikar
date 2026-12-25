# Aikar

The name comes from the Hindi word "आयकर", which means income tax. Aikar is a Python library that works out Indian income tax and helps with filing.

India collected ₹27 lakh crore in direct taxes and ₹21 lakh crore in GST, but tax rules are hard to follow. Which regime should I choose? Where can I invest to save tax? Which deductions apply to me? Which ITR form should I use? Aikar answers these questions for financial years 2024-25, 2025-26 and 2026-27.

## Features

- **Income tax** in the old and new regimes, with rebate, surcharge, marginal relief and cess, and a line-by-line explanation
- **All common income**: salary with HRA, house property, business (including 44AD and 44ADA), interest, dividends, winnings, agricultural income and foreign income
- **Capital gains** on shares, funds, property, gold, bonds, unlisted and foreign shares and crypto: first-in first-out matching, indexation, 2018 values, reinvestment under 54, 54F and 54EC
- **Losses**: set-off between kinds of income, and carry-forward for up to 8 years
- **People**: seniors, Hindu undivided families (HUF) and non-residents
- **Filing**: the right ITR form, due dates, refund or balance, interest under 234A, 234B and 234C, late fee, and an ITR-1 JSON export
- **Planning**: regime comparison, savings tips, what-if tables, and ways to split a CTC
- **Imports**: broker trade CSVs, mutual fund statements and Form 26AS
- **Command line**: `aikar tax --salary 1500000`

## Installation

```bash
pip install aikar
```

Needs Python 3.8 or later and nothing else. Use `pip install "aikar[itr]"` to also check an ITR JSON against the department's schema.

## Compare the regimes

```python
from aikar import Deductions, OtherIncome, Salary, Taxpayer, compare_regimes

person = Taxpayer(
    age=32,
    salaries=Salary(gross=2400000, basic=1200000, hra=600000, rent_paid=480000, city="Mumbai"),
    other=OtherIncome(savings_interest=12000, dividends=20000),
    deductions=Deductions(section_80c=150000, health_insurance=25000),
)
comparison = compare_regimes(person, year="2025-26")

print(comparison.new.total_tax)  # 300820
print(comparison.old.total_tax)  # 378144
print(comparison.best, comparison.saving)  # new 77324
print(comparison.new.explain())
```

`explain()` shows how the tax was worked out, and what aikar assumed:

```text
Financial year 2025-26, new regime

Salary                                ₹24,00,000
Less standard deduction                 -₹75,000
Other sources                            ₹32,000
Gross total income                    ₹23,57,000
Total income                          ₹23,57,000
Tax at slab rates                      ₹2,89,250   on ₹23,57,000
Health and education cess (4%)           ₹11,570
Total tax                              ₹3,00,820
```

All amounts are for the whole year. A house, a business or a sale goes in `houses`, `businesses` or `sales`; pass one or a list. The same input works as plain data: `Taxpayer.from_dict({"age": 32, "salaries": {"gross": 2400000}})`.

## Capital gains

```python
from aikar import Loss, Sale, compute_tax

investor = Taxpayer(
    date_of_birth="1985-06-01",
    salaries=Salary(1800000),
    sales=[
        Sale("equity", bought_on="2022-01-10", sold_on="2025-08-01", cost=200000, proceeds=500000),
        Sale("real estate", "2015-06-01", "2025-06-01", cost=5000000, proceeds=8000000),
        Sale("crypto", "2025-01-01", "2025-09-01", cost=50000, proceeds=90000),
    ],
    losses=Loss("long_term", year="2023-24", amount=40000),
)
result = compute_tax(investor, "2025-26")
print(result.heads["capital_gains"])  # 3340000
print(result.total_tax)  # 322982
```

Assets: `equity`, `equity mutual fund`, `debt fund`, `other fund`, `gold`, `gold etf`, `sgb`, `real estate`, `listed bonds`, `unlisted bonds`, `unlisted shares`, `foreign shares`, `crypto`. Enter sales in rupees.

Import your trades and match them first in, first out:

```python
import io
from aikar import match_fifo, read_trades

tradebook = io.StringIO("""symbol,trade_date,trade_type,quantity,price
INFY,2023-04-03,buy,10,1400
INFY,2025-06-10,sell,4,1600
""")  # or the path of your broker's CSV
matched = match_fifo(read_trades(tradebook))
sales = matched.sales_in("2025-26")
print(len(sales), sales[0].cost, sales[0].proceeds)  # 1 5600 6400
print(matched.holdings[0].quantity)  # 6
```

Include purchases from earlier years, so that every sale has a matching purchase. If your broker gives one file per year, read each one and add the lists together.

- **Bonus shares and splits** aren't in broker files. Add `Trade("RELIANCE", "bonus", "2024-10-28", 10)` for 10 bonus shares, or `Trade("NESTLEIND", "split", "2024-01-05", 10)` for a 1-to-10 split.
- **Mergers and demergers** need the new shares entered as purchases, with the original date and your share of the cost.
- **Gold bonds and gold ETFs** are recognised by ISIN. For other ETFs that don't hold Indian shares, pass the type: `read_trades(path, assets={"LIQUIDBEES": "debt fund"})`.
- **Mutual funds**: read a detailed CAMS or KFintech statement with [casparser](https://pypi.org/project/casparser/), save it as JSON, and pass the path to `trades_from_cas()`. NSDL and CDSL statements don't show what you paid, so they can't be used.

## Filing

```python
from aikar import Payment, TaxesPaid, settle, suggest_form

form = suggest_form(investor, result)
print(form.form, form.due_date)  # ITR-2 2026-07-31

paid = TaxesPaid(tds=200000, payments=[Payment(100000, on="2026-03-10")])
settlement = settle(investor, result, paid, filed_on="2026-07-20")
print(settlement.interest, settlement.late_fee, settlement.balance, settlement.refund)  # 5870 0 28850 0
```

`advance_tax_schedule(person, result, tds)` lists what to pay by each advance tax date.

`aikar.itr.itr1_json()` writes an ITR-1 for financial year 2025-26 in the department's JSON format, and `aikar.itr.validate_itr()` checks it against the schema you download from [incometax.gov.in](https://www.incometax.gov.in/iec/foportal/downloads/income-tax-returns). It needs a software ID (`SW` and 8 digits), which the department gives to registered return software. Aikar has none, so without your own you can use the JSON for checking but not for uploading. It stops with an error on anything it can't fill in, such as 80G donations.

## Planning

```python
from aikar import break_even_deductions, hra_exemption, salary_options, savings_tips, take_home, what_if

print(hra_exemption(basic=600000, hra=300000, rent_paid=240000, city="Mumbai"))  # 180000

# Further deductions that would make the old regime as cheap as the new one
print(break_even_deductions(person))  # 247836

# Tax if you put 50,000 into NPS
print(what_if(person, "deductions.nps_80ccd1b", [50000])[0]["old"])  # 362544

for tip in savings_tips(person):
    print(tip.action, tip.amount, tip.saving)

pay = take_home(2400000)
print(pay.regime, pay.income_tax, pay.in_hand_monthly)  # new 240061 151187

# The split with the lowest tax
print(salary_options(2400000)[0].employer_nps)  # 168000
```

## Command line

```bash
aikar tax --salary 1500000 --basic 600000 --hra 300000 --rent 240000 --city Delhi --80c 150000
aikar gains trades-2023.csv trades-2025.csv --year 2025-26
aikar takehome 2400000
aikar file me.json --filed-on 2026-07-20
```

`me.json` holds the same fields as `Taxpayer`, and optionally `taxes_paid` and `regime`:

```json
{
  "age": 32,
  "salaries": {"gross": 2400000},
  "deductions": {"section_80c": 150000},
  "taxes_paid": {"tds": 280000}
}
```

Add `--json` to any command for JSON output.

## Simple calculators

`IncomeTaxCalculator` and `CapitalGainsCalculator` still work, for a single salary or a single sale:

```python
from aikar import CapitalGainsCalculator, IncomeTaxCalculator

# Income tax: yearly salary, age, regime and deductions
income_tax = IncomeTaxCalculator(
    income=1400000,
    age=29,
    regime='old',
    deductions={'80C': 150000, 'HRA': 180000, '80CCD2': 60000, 'Home Loan': 200000},
    basic_salary=600000
)
print(income_tax.calculate()['Total Tax Payable'])  # 67080

# Capital gains: asset type, profit, buy date and sell date
gold = CapitalGainsCalculator('gold', 125000, '3/1/2023', '3/2/2029')
print(gold.calculate()['Total Tax Payable'])  # 16250.0

# Some gains are taxed at your slab rate, so pass it in
short_term_gold = CapitalGainsCalculator('gold', 125000, '3/1/2025', '3/2/2026', slab_rate=0.30)
print(short_term_gold.calculate()['Total Tax Payable'])  # 39000.0
```

- `HRA` is the exempt part of your HRA, and `Home Loan` is the interest on a self-occupied house (up to ₹2 lakh). Both count only in the old regime.
- `basic_salary` (basic + DA) sets the limit on employer NPS. Without it, the limit is worked out on your whole income, which is too generous. Pass `government_employee=True` for the 14% limit in the old regime.
- Put health insurance for your parents under `80D parents`, and pass `parents_are_seniors=True` if they are 60 or over.
- Deductions that aikar doesn't recognise are left out with a warning. `Deductions` in the result shows what was allowed.
- For capital gains, `Tax Payable` is before cess and `Total Tax Payable` includes it. Both are `None` for a slab-rate gain when `slab_rate` isn't given. Surcharge isn't included.
- Long-term gains on gold, property and debt funds sold before 23 July 2024 must be entered after indexation. `Sale` does the indexation for you.

## Limits

- Not covered: reading AIS or Form 16, JSON export for ITR-2, ITR-3 and ITR-4, goods carriages (44AE), depreciation, clubbing of a spouse's or child's income, tax treaties, relief for arrears (89), and alternate minimum tax.
- `read_26as()` is experimental. It follows the published layout but hasn't been tried on a real file.
- Notes under "Please check" in `explain()` list assumptions and points where the law is disputed.
- Some rules for 2026-27, such as the new section numbers, the longer list of HRA metros and the buyback changes, were checked against tax sites rather than the Act itself.

Aikar is not tax advice. Check the result against the department's utility before you file.

## Slabs for 2025-26 and 2026-27

| New regime | Rate |
|---|---|
| Up to ₹4,00,000 | Nil |
| ₹4,00,001 – ₹8,00,000 | 5% |
| ₹8,00,001 – ₹12,00,000 | 10% |
| ₹12,00,001 – ₹16,00,000 | 15% |
| ₹16,00,001 – ₹20,00,000 | 20% |
| ₹20,00,001 – ₹24,00,000 | 25% |
| Above ₹24,00,000 | 30% |

| Old regime | Rate |
|---|---|
| Up to ₹2,50,000 (₹3,00,000 from age 60, ₹5,00,000 from age 80) | Nil |
| ₹2,50,001 – ₹5,00,000 | 5% |
| ₹5,00,001 – ₹10,00,000 | 20% |
| Above ₹10,00,000 | 30% |

The standard deduction is ₹75,000 in the new regime and ₹50,000 in the old. With the rebate, a salary of up to ₹12.75 lakh is tax-free in the new regime.

## Tests

```bash
pip install -e ".[itr]" pytest
python -m pytest
```
