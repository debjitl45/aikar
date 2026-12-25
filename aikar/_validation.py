import math
from numbers import Real

from aikar.exceptions import AikarException


def require_amount(name, value):
    """Raise unless value is a finite number that is zero or more."""
    if not isinstance(value, Real) or not math.isfinite(value):
        raise AikarException(f"{name} must be a number.")
    if value < 0:
        raise AikarException(f"{name} cannot be negative.")
