from __future__ import annotations

import math
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from numbers import Real

from aikar.exceptions import AikarException

DATE_FORMATS = ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d-%b-%Y")


def require_amount(name, value):
    """Raise unless value is a finite number that is zero or more."""
    if not isinstance(value, Real) or not math.isfinite(value):
        raise AikarException(f"{name} must be a number.")
    if value < 0:
        raise AikarException(f"{name} cannot be negative.")


def to_money(name, value, allow_negative=False) -> Decimal:
    """Turn an int, float, Decimal or numeric string into an exact Decimal."""
    if isinstance(value, bool) or not isinstance(value, (int, float, Decimal, str)):
        raise AikarException(f"{name} must be a number.")
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except InvalidOperation:
        raise AikarException(f"{name} must be a number.") from None
    if not amount.is_finite():
        raise AikarException(f"{name} must be a number.")
    if amount < 0 and not allow_negative:
        raise AikarException(f"{name} cannot be negative.")
    return amount


def to_date(name, value) -> date:
    """Accept a date, 'yyyy-mm-dd', 'dd/mm/yyyy', 'dd-mm-yyyy' or 'dd-Mon-yyyy'."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for date_format in DATE_FORMATS:
            try:
                return datetime.strptime(value.strip(), date_format).date()
            except ValueError:
                continue
    raise AikarException(f"{name} must be a date such as 2025-04-01 or 01/04/2025.")


def round_rupee(amount) -> int:
    return int(Decimal(amount).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def round_to_ten(amount) -> int:
    """Round to the nearest 10 rupees, as sections 288A and 288B ask."""
    return int((Decimal(amount) / 10).quantize(Decimal(1), rounding=ROUND_HALF_UP)) * 10
