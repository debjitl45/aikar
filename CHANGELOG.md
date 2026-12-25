# Changelog

## 0.2.1

### Fixed

- New regime rebate: 0.2.0 showed too little tax for some people who file ITR-2 or ITR-3. All long-term gains on shares now count towards the ₹12 lakh income limit there (₹7 lakh for 2024-25), as they do in the department's checks. They are still left out for ITR-1 and ITR-4. Check again any result where slab income is near the limit and there are such gains.
- The 2025-26 due date for audited returns is 21 November 2026, after the extension of 28 September 2026.
- `read_trades()` took gold bonds and gold ETFs as shares. It now recognises them by ISIN, and warns about other ETFs and units.
- `read_trades()` skips rejected and cancelled orders, reads times written after the date in more layouts, and explains Excel files.
- `trades_from_cas()` explains NSDL, CDSL and summary statements. It crashed or returned nothing.

### Added

- `aikar gains` takes several files, since brokers export one year at a time, and `--set SYMBOL=ASSET`.
- `aikar file` shows the filing date it assumed.
- A shorter README. The details are now in `docs/guide.md`.

## 0.2.0

### Changes that can affect you

- Results differ from 0.1.6, which was wrong in many cases. See "Fixed".
- Python 3.8 or later is needed. It was 3.7.
- In `CapitalGainsCalculator`, `Tax Payable` is `None` for gains taxed at your slab rate unless you pass `slab_rate`. It is before cess; the new `Total Tax Payable` includes cess.
- `80D` covers only you and your family. Insurance for parents goes under `80D parents`.
- `CapitalGainsCalculator` rejects sales before 1 April 2018.
- `calculate()` no longer prints.

### Added

- `compute_tax()` and `compare_regimes()` for a `Taxpayer` with salary, HRA, house property, business, interest, dividends, winnings, agricultural and foreign income. Covers HUFs and non-residents, and explains each step with `explain()`.
- Financial years 2024-25, 2025-26 and 2026-27. `new_section()` gives section numbers in the Income-tax Act, 2025.
- Capital gains from buy and sell prices: indexation, 31 January 2018 values, reinvestment under 54, 54F and 54EC, buybacks and gold bond redemptions. New assets: unlisted and foreign shares, listed and unlisted bonds, gold bonds and crypto.
- First-in first-out matching of trades, with bonus shares and splits.
- Loss set-off, and carry-forward for up to 8 years.
- Deductions 80DD, 80DDB, 80U, 80EE, 80EEB, 80GG and 80GGC, and 80G with its qualifying limit.
- Filing help: ITR form, due dates, Form 10-IEA reminder, refund or balance, interest under 234A, 234B and 234C, late fee, and advance tax dates.
- ITR-1 JSON export for 2025-26, and a check against the department's schema with `aikar[itr]`.
- CTC to take-home pay, ways to split a CTC, savings tips, what-if tables, and the deductions needed for the old regime to break even.
- Imports: broker trade CSVs, mutual fund statements read by casparser, and Form 26AS (experimental).
- An `aikar` command, type hints and tests.

### Fixed

- Old regime: the 87A rebate, and the higher basic exemption from ages 60 and 80.
- Surcharge with marginal relief in both regimes.
- `HRA` and `Home Loan` were silently ignored.
- Employer NPS is limited by salary and 80D by age. Unrecognised deductions give a warning.
- Capital gains follow the rates, exemption and holding period in force on the sale date, and only equity gets the ₹1.25 lakh exemption.

## 0.1.6 and earlier

See the [commit history](https://github.com/debjitl45/aikar/commits/main).
