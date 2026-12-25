"""Planning: what-if tables, unused deductions and the break-even between regimes."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from decimal import Decimal
from typing import List, Optional

from aikar.engine import DEFAULT_YEAR, compare_regimes, compute_tax
from aikar.exceptions import AikarException
from aikar.models import ZERO, Donation, Salary, Taxpayer
from aikar.rules import get_rules


def _with_value(person: Taxpayer, path: str, value) -> Taxpayer:
    changed = deepcopy(person)
    target = changed
    *parents, name = path.split(".")
    try:
        for part in parents:
            target = target[int(part)] if part.isdigit() else getattr(target, part)
        getattr(target, name)
    except (AttributeError, IndexError, TypeError):
        raise AikarException(
            f"Nothing to change at '{path}'. Use a path such as 'deductions.section_80c' or "
            "'salaries.0.gross'.") from None
    setattr(target, name, value)
    target.__post_init__()
    return changed


def what_if(person: Taxpayer, path: str, values, year: str = DEFAULT_YEAR) -> List[dict]:
    """
    Tax in both regimes for each value of one input.

    path names the input, e.g. 'deductions.section_80c' or 'salaries.0.gross'.
    """
    rows = []
    for value in values:
        comparison = compare_regimes(_with_value(person, path, value), year)
        rows.append({"value": value, "new": comparison.new.total_tax,
                     "old": comparison.old.total_tax, "best": comparison.best})
    return rows


@dataclass
class Tip:
    """amount: how much more to put in. saving: tax saved, using the better regime each time."""
    action: str
    amount: int
    saving: int
    regime: str


def savings_tips(person: Taxpayer, year: str = DEFAULT_YEAR) -> List[Tip]:
    """
    Deductions that are not used up, with the tax each would save on its own, best first.

    Tips that save nothing are left out, so someone better off in the new regime may only see
    employer NPS.
    """
    now = compare_regimes(person, year)
    lowest = min(now.new.total_tax, now.old.total_tax)
    rules = get_rules(year)
    claims = person.deductions
    senior = person.resident and person.age_in(year) >= 60
    limits = [
        ("section_80c", 150000, "80C investments (PPF, ELSS, EPF, life insurance)"),
        ("nps_80ccd1b", 50000, "your own NPS, 80CCD(1B)"),
        ("health_insurance", 50000 if senior else 25000, "health insurance for your family, 80D"),
        ("parents_health_insurance", 50000 if claims.parents_are_seniors else 25000,
         "health insurance for your parents, 80D"),
    ]
    options = []
    for name, limit, label in limits:
        if person.kind == "huf" and name in ("nps_80ccd1b", "parents_health_insurance"):
            continue
        used = getattr(claims, name) + (claims.nps_80ccd1 if name == "section_80c" else ZERO)
        if used < limit:
            extra = limit - used
            options.append((f"Put more into {label}", extra, replace(
                person, deductions=replace(claims, **{name: getattr(claims, name) + extra}))))
    for index, salary in enumerate(person.salaries):
        if salary.basic is None:
            continue
        rate = (rules.new.government_nps_rate if salary.government else rules.new.employer_nps_rate)
        extra = _nps_room(salary, rate)
        if extra > 0:
            salaries = list(person.salaries)
            salaries[index] = replace(salary, employer_nps=salary.employer_nps + extra)
            options.append(("Ask your employer to pay part of your salary into NPS, 80CCD(2)",
                            extra, replace(person, salaries=salaries)))

    tips = []
    for action, amount, changed in options:
        after = compare_regimes(changed, year)
        saving = lowest - min(after.new.total_tax, after.old.total_tax)
        if saving > 0:
            tips.append(Tip(action, int(amount), saving, after.best))
    return sorted(tips, key=lambda tip: -tip.saving)


def _nps_room(salary: Salary, rate: Decimal) -> Decimal:
    """More employer NPS that fits the limit and the part of pay that is not basic or HRA."""
    flexible_pay = salary.gross - salary.basic - salary.hra - salary.employer_nps
    return min(salary.basic * rate - salary.employer_nps, flexible_pay) // 1


def break_even_deductions(person: Taxpayer, year: str = DEFAULT_YEAR) -> Optional[int]:
    """
    Extra deductions that would make the old regime cost no more than the new one.

    0 if the old regime is already as good. None if no amount of deductions is enough.
    """
    new_tax = compute_tax(person, year, "new").total_tax

    def old_tax(extra: int) -> int:
        # A 100% donation without a limit reduces income by exactly its amount
        donations = person.deductions.donations + [Donation(extra, percent=100, limited=False)]
        return compute_tax(replace(person, deductions=replace(
            person.deductions, donations=donations)), year, "old").total_tax

    low, high = 0, compute_tax(person, year, "old").slab_income
    if old_tax(low) <= new_tax:
        return 0
    if old_tax(high) > new_tax:
        return None
    while high - low > 1:
        middle = (low + high) // 2
        if old_tax(middle) <= new_tax:
            high = middle
        else:
            low = middle
    return high
