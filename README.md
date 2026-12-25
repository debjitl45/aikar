# Aikar

"Aikar" the name is derived from hindi word "आयकर" which translates to income tax.
Aikar is a Python library provides functions helps in Tax calculations using Python. 

Indian Govt. collected 27 lakh crore in the form of direct taxes and 21 lakh crore in the form of GST. Tax is a significant finance concept but it's not easy to understand due to lot of nuances and it is quite easy to get confused which regime to choose, where can we invest to save taxes, which deductions are applicable, which ITR form should I use.

### Income Tax Slabs for FY 2025-26 (AY 2026-27)

#### New Regime (Post Budget 2025)

| Income Range                  | Tax Rate  |
|------------------------------|-----------|
| Up to ₹4,00,000              | Nil       |
| ₹4,00,001 – ₹8,00,000        | 5%        |
| ₹8,00,001 – ₹12,00,000       | 10%       |
| ₹12,00,001 – ₹16,00,000      | 15%       |
| ₹16,00,001 – ₹20,00,000      | 20%       |
| ₹20,00,001 – ₹24,00,000      | 25%       |
| Above ₹24,00,000             | 30%       |

- **Standard deduction of ₹75,000** available  
- **No exemptions/deductions** (except NPS 80CCD(2), EPF, etc.)  
- **Marginal relief** applies beyond ₹12.75L

---

#### Old Regime

| Income Range                  | Tax Rate  |
|------------------------------|-----------|
| Up to ₹2,50,000 (₹3,00,000 from age 60, ₹5,00,000 from age 80) | Nil |
| ₹2,50,001 – ₹5,00,000        | 5%        |
| ₹5,00,001 – ₹10,00,000       | 20%       |
| Above ₹10,00,000             | 30%       |

- Multiple deductions allowed (80C, 80D, HRA, LTA, etc.)  
- **Rebate under 87A** for income up to ₹5L  
- **Surcharge & marginal relief** applies beyond ₹50L


## Features

- Calculation of Income Tax (Old and New Regimes)
- Calculation of Capital Gains Tax (Equity, Debt, Gold)

## Installation

```bash
pip install aikar
```
## Usage
```python
from aikar import IncomeTaxCalculator, CapitalGainsCalculator

# Income tax: yearly salary, age, regime and deductions
income_tax = IncomeTaxCalculator(
    income=1400000,
    age=29,
    regime='old',
    deductions={'80C': 150000, 'HRA': 180000, '80CCD2': 60000, 'Home Loan': 200000},
    basic_salary=600000
)
print(income_tax.calculate()['Total Tax Payable'])  # 67080

# Capital gains: asset type, profit, buy date and sell date (dd/mm/yyyy)
gold = CapitalGainsCalculator('gold', 125000, '3/1/2023', '3/2/2029')
print(gold.calculate()['Total Tax Payable'])  # 16250.0

# Some gains are taxed at your slab rate, so pass it in
short_term_gold = CapitalGainsCalculator('gold', 125000, '3/1/2025', '3/2/2026', slab_rate=0.30)
print(short_term_gold.calculate()['Total Tax Payable'])  # 39000.0
```

### Good to know

- `HRA` is the exempt part of your HRA, and `Home Loan` is the interest on a self-occupied house (up to ₹2 lakh). Both count only in the old regime.
- `basic_salary` (basic + DA) sets the limit on employer NPS. Without it, the limit is worked out on your whole income, which is too generous. Pass `government_employee=True` for the 14% limit in the old regime.
- Put health insurance for your parents under `80D parents`, and pass `parents_are_seniors=True` if they are 60 or over.
- Deductions that aikar doesn't recognise are left out with a warning. `Deductions` in the result shows what was allowed.
- For capital gains, `Tax Payable` is before cess and `Total Tax Payable` includes it. Both are `None` for a slab-rate gain when `slab_rate` isn't given. Surcharge isn't included.
- `debt` and `debt fund` are treated alike. Units bought from 1 April 2023 are taxed at your slab rate however long you hold them.
- Long-term gains on gold, property and debt funds sold before 23 July 2024 must be entered after indexation.

## Tests

```bash
pip install pytest
python -m pytest
```
