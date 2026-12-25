"""Exempt house rent allowance (HRA)."""
from __future__ import annotations

from decimal import Decimal

from aikar._validation import to_money
from aikar.models import ZERO, Salary
from aikar.rules import get_rules


def hra_exemption(basic, hra, rent_paid, city="", year="2025-26") -> Decimal:
    """
    The part of HRA that is exempt in the old regime.

    basic is basic salary + dearness allowance. Use amounts for one period with the same rent, city
    and pay. If any of them changed during the year, call this for each period and add the results.
    """
    basic = to_money("Basic salary", basic)
    hra = to_money("HRA", hra)
    rent_paid = to_money("Rent paid", rent_paid)
    metro = city.strip().lower() in get_rules(year).hra_metros
    limit = basic * (50 if metro else 40) / 100
    return max(ZERO, min(hra, limit, rent_paid - basic / 10))


def hra_exempt_part(salary: Salary, year: str) -> Decimal:
    if salary.hra_exempt is not None:
        return min(salary.hra_exempt, salary.gross)
    if not salary.hra or not salary.rent_paid:
        return ZERO
    return hra_exemption(salary.basic, salary.hra, salary.rent_paid, salary.city, year)
