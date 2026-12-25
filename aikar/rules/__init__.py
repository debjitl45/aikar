"""Tax rules by financial year. To add a year, add a file here and list it in YEARS."""
from __future__ import annotations

from datetime import date
from decimal import Decimal

from aikar.exceptions import AikarException
from aikar.rules import fy2024_25, fy2025_26, fy2026_27
from aikar.rules.base import RegimeRules, YearRules

YEARS = {module.RULES.year: module.RULES for module in (fy2024_25, fy2025_26, fy2026_27)}

# Cost inflation index by the year in which the financial year starts
COST_INFLATION_INDEX = dict(zip(range(2001, 2027), (
    100, 105, 109, 113, 117, 122, 129, 137, 148, 167, 184, 200, 220, 240, 254, 264, 272, 280, 289,
    301, 317, 331, 348, 363, 376, 384)))

# Section numbers in the Income-tax Act, 2025, which applies from 1 April 2026.
# Taken from published comparison tables, not from the Act itself.
NEW_SECTIONS = {
    "24(b)": "22", "44AD": "58", "44ADA": "58", "54": "82", "54EC": "85", "54F": "86",
    "80C": "123", "80CCD": "124", "80D": "126", "80E": "129", "80G": "133", "80TTA": "153",
    "80TTB": "153", "87A": "156", "111A": "196", "112": "197", "112A": "198", "115BAC": "202",
    "234B": "424", "234C": "425",
}


def get_rules(year: str) -> YearRules:
    try:
        return YEARS[year]
    except KeyError:
        raise AikarException(
            f"Year '{year}' is not supported. Use the financial year: {', '.join(YEARS)}.") from None


def financial_year(on: date) -> str:
    """The financial year a date falls in, e.g. '2025-26'."""
    first = on.year if on.month >= 4 else on.year - 1
    return f"{first}-{(first + 1) % 100:02d}"


def inflation_index(on: date) -> int:
    first = on.year if on.month >= 4 else on.year - 1
    if first > max(COST_INFLATION_INDEX):
        raise AikarException(f"The cost inflation index for {financial_year(on)} is not known yet.")
    return COST_INFLATION_INDEX[max(first, 2001)]


def new_section(old_section: str):
    """Section number in the Income-tax Act, 2025 for a 1961 Act section, or None if not listed."""
    return NEW_SECTIONS.get(old_section) or NEW_SECTIONS.get(old_section.split("(")[0])


def slab_tax(income: Decimal, bands) -> Decimal:
    tax = Decimal(0)
    lower = 0
    for upper, rate in bands:
        if income <= lower:
            break
        top = income if upper is None else min(income, upper)
        tax += (top - lower) * rate
        lower = upper
    return tax


__all__ = ["YEARS", "COST_INFLATION_INDEX", "NEW_SECTIONS", "RegimeRules", "YearRules",
           "financial_year", "get_rules", "inflation_index", "new_section", "slab_tax"]
