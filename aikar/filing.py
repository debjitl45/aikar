"""Filing help: which return form, by when, and what is left to pay or get back."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from typing import List, Optional

from aikar._validation import round_rupee, round_to_ten, to_date, to_money
from aikar.engine import TaxResult, compute_tax
from aikar.exceptions import AikarException
from aikar.models import ZERO, Taxpayer, _as_list, _Input
from aikar.rules import YearRules, get_rules

SIMPLE_FORM_INCOME_LIMIT = 5000000
SIMPLE_FORM_GAIN_LIMIT = 125000
ADVANCE_TAX_FROM = 10000


@dataclass
class ReturnForm:
    """form: 'ITR-1' to 'ITR-4'. reasons: why the simpler form does not fit, or why this one does."""
    form: str
    reasons: List[str]
    due_date: date
    todo: List[str] = field(default_factory=list)


def _why_not_simple(person: Taxpayer, result: TaxResult) -> List[str]:
    """Reasons that rule out ITR-1 and ITR-4."""
    sections = {item.section: item.amount for item in result.special_income}
    gains_112a = sections.pop("112A", ZERO)
    reasons = []
    if not person.resident:
        reasons.append("not a resident")
    if result.total_income - gains_112a > SIMPLE_FORM_INCOME_LIMIT:
        reasons.append("total income is over ₹50 lakh")
    if len(person.houses) > 2:
        reasons.append("more than two house properties")
    if any(gain.rule.section != "112A" for gain in result.gains):
        reasons.append("capital gains other than long-term gains on listed shares and equity funds")
    elif gains_112a > SIMPLE_FORM_GAIN_LIMIT:
        reasons.append("long-term gains on shares are over ₹1.25 lakh")
    if "115BB" in sections:
        reasons.append("lottery or gaming winnings")
    if person.other.agricultural > 5000:
        reasons.append("agricultural income is over ₹5,000")
    if person.losses or result.losses_carried_forward:
        reasons.append("losses brought forward or to carry forward")
    if person.director:
        reasons.append("director in a company")
    if person.unlisted_shares:
        reasons.append("held unlisted shares")
    if person.foreign_assets or person.foreign:
        reasons.append("foreign income or assets")
    return reasons


def suggest_form(person: Taxpayer, result: TaxResult, audit: bool = False) -> ReturnForm:
    """
    The return form to use and its due date. audit: True if the accounts must be audited.

    Checks what is in Taxpayer. Some rarer conditions, such as tax deferred on ESOPs or tax
    deducted under section 194N, also rule out ITR-1 and ITR-4.
    """
    rules = get_rules(result.year)
    blockers = _why_not_simple(person, result)
    if person.businesses:
        if any(not b.presumptive for b in person.businesses):
            blockers.insert(0, "business income that is not presumptive (44AD or 44ADA)")
        form = "ITR-3" if blockers else "ITR-4"
        reasons = blockers or ["presumptive business income under section 44AD or 44ADA"]
        due_date = rules.due_date_audit if audit else rules.due_date_business
    else:
        if person.kind == "huf":
            blockers.insert(0, "an HUF cannot use ITR-1")
        form = "ITR-2" if blockers else "ITR-1"
        reasons = blockers or ["income only from sources that ITR-1 covers"]
        due_date = rules.due_date

    todo = []
    if result.regime == "old":
        if person.businesses:
            todo.append(f"File Form 10-IEA by {due_date:%d %B %Y} to use the old regime.")
        else:
            todo.append(f"File by {due_date:%d %B %Y}: the old regime is not available after that.")
    if person.foreign and person.resident:
        todo.append("File Form 67 to claim the foreign tax credit.")
    if result.year > "2025-26":
        todo.append("The forms for this year may change; this is based on the 2025-26 forms.")
    return ReturnForm(form, reasons, due_date, todo)


@dataclass
class Payment(_Input):
    """A tax payment you made yourself. bsr_code and challan_no are needed only for the ITR file."""
    amount: Decimal
    on: date
    bsr_code: str = ""
    challan_no: Optional[int] = None

    _money = ("amount",)

    def __post_init__(self):
        self._clean_money()
        self.on = to_date("Payment.on", self.on)


@dataclass
class TaxesPaid(_Input):
    """tds: tax deducted by employers, banks and others. tcs: tax collected by sellers."""
    tds: Decimal = ZERO
    tcs: Decimal = ZERO
    payments: List[Payment] = field(default_factory=list)

    _money = ("tds", "tcs")
    _nested = {"payments": Payment}

    def __post_init__(self):
        self._clean_money()
        self.payments = _as_list(self.payments, Payment)

    def advance_tax(self, rules: YearRules, until: Optional[date] = None) -> Decimal:
        last = until or rules.end
        return sum((p.amount for p in self.payments if rules.start <= p.on <= last), ZERO)

    def self_assessment_tax(self, rules: YearRules) -> Decimal:
        return sum((p.amount for p in self.payments if p.on > rules.end), ZERO)

    @property
    def total(self) -> Decimal:
        return self.tds + self.tcs + sum((p.amount for p in self.payments), ZERO)


@dataclass
class Settlement:
    """What is left to pay (balance) or get back (refund), with interest and late fee."""
    tax: int
    interest_234a: int
    interest_234b: int
    interest_234c: int
    late_fee: int
    taxes_paid: int
    due_date: date
    filed_on: date

    @property
    def interest(self) -> int:
        return self.interest_234a + self.interest_234b + self.interest_234c

    @property
    def total_due(self) -> int:
        return self.tax + self.interest + self.late_fee

    @property
    def balance(self) -> int:
        return max(0, round_to_ten(self.total_due - self.taxes_paid))

    @property
    def refund(self) -> int:
        return max(0, round_to_ten(self.taxes_paid - self.total_due))

    def to_dict(self) -> dict:
        return {"tax": self.tax, "interest_234a": self.interest_234a,
                "interest_234b": self.interest_234b, "interest_234c": self.interest_234c,
                "late_fee": self.late_fee, "total_due": self.total_due,
                "taxes_paid": self.taxes_paid, "balance": self.balance, "refund": self.refund,
                "due_date": self.due_date.isoformat(), "filed_on": self.filed_on.isoformat()}


def _months(start: date, end: date) -> int:
    """Months from start to end, both included, counting part of a month as a whole one."""
    if end < start:
        return 0
    return (end.year - start.year) * 12 + end.month - start.month + (end.day >= start.day)


def _interest(amount: Decimal, months: int) -> Decimal:
    """1% a month, with the amount rounded down to a multiple of 100 (Rule 119A)."""
    return max(ZERO, amount // 100 * 100) * months / 100


def _instalments(rules: YearRules):
    """(date, share of tax due by then, share that avoids interest, months of interest)"""
    first = rules.start.year
    return [
        (date(first, 6, 15), Decimal("0.15"), Decimal("0.12"), 3),
        (date(first, 9, 15), Decimal("0.45"), Decimal("0.36"), 3),
        (date(first, 12, 15), Decimal("0.75"), Decimal("0.75"), 3),
        (date(first + 1, 3, 15), Decimal(1), Decimal(1), 1),
    ]


def _only_presumptive(person: Taxpayer) -> bool:
    return bool(person.businesses) and all(b.presumptive for b in person.businesses)


def _pays_advance_tax(person: Taxpayer, result: TaxResult, credits: Decimal) -> bool:
    if (person.resident and person.kind == "individual" and not person.businesses
            and person.age_in(result.year) >= 60):
        return False
    return result.total_tax - credits >= ADVANCE_TAX_FROM


def _interest_on_instalments(person, result, taxes, rules) -> Decimal:
    """Section 234C. Tax on a gain is only expected in instalments after the sale."""
    credits = taxes.tds + taxes.tcs
    total = ZERO
    instalments = _instalments(rules)
    if _only_presumptive(person):
        instalments = instalments[-1:]
    for due, share, safe_share, months in instalments:
        tax = result.total_tax
        if any(sale.sold_on > due for sale in person.sales):
            earlier = replace(person, sales=[s for s in person.sales if s.sold_on <= due])
            tax = compute_tax(earlier, result.year, result.regime).total_tax
        expected = max(ZERO, tax - credits)
        paid = taxes.advance_tax(rules, until=due)
        if paid < expected * safe_share:
            total += _interest(expected * share - paid, months)
    return total


def _interest_on_shortfall(result, taxes, rules, filed_on) -> Decimal:
    """Section 234B: advance tax was less than 90% of the tax due."""
    due = result.total_tax - taxes.tds - taxes.tcs
    advance = taxes.advance_tax(rules)
    if advance >= due * Decimal("0.9"):
        return ZERO
    start = date(rules.end.year, 4, 1)
    later = sorted((p for p in taxes.payments if rules.end < p.on < filed_on), key=lambda p: p.on)
    total, unpaid, counted = ZERO, due - advance, 0
    for payment in later:
        months = _months(start, payment.on)
        total += _interest(unpaid, months - counted)
        counted = months
        unpaid -= payment.amount
    return total + _interest(unpaid, _months(start, filed_on) - counted)


def settle(person: Taxpayer, result: TaxResult, taxes: Optional[TaxesPaid] = None, filed_on=None,
           due_date=None, audit: bool = False) -> Settlement:
    """
    Compare the tax with what was already paid, and add interest and the late fee.

    filed_on: when the return is (or will be) filed; the due date if left out. due_date: pass it if
        the government extended the date after this version of aikar was released.
    Raises for the old regime if the return is late, unless there is business income, where what
    counts is filing Form 10-IEA on time.
    A payment made after 31 March is taken off the unpaid tax from its date, before any interest.
    """
    taxes = taxes or TaxesPaid()
    rules = get_rules(result.year)
    due_date = to_date("Due date", due_date) if due_date else suggest_form(
        person, result, audit).due_date
    filed_on = to_date("Filing date", filed_on) if filed_on else due_date
    if filed_on <= rules.end:
        raise AikarException("The filing date must be after the end of the financial year.")

    credits = taxes.tds + taxes.tcs
    late = filed_on > due_date
    if late and result.regime == "old" and not person.businesses:
        raise AikarException("The old regime is not available in a late return. "
                             "Use the tax for the new regime.")
    interest_a = interest_b = interest_c = ZERO
    if _pays_advance_tax(person, result, credits):
        interest_b = _interest_on_shortfall(result, taxes, rules, filed_on)
        interest_c = _interest_on_instalments(person, result, taxes, rules)
    if late:
        paid = credits + sum((p.amount for p in taxes.payments if p.on <= due_date), ZERO)
        day_after = date.fromordinal(due_date.toordinal() + 1)
        interest_a = _interest(result.total_tax - paid, _months(day_after, filed_on))

    late_fee = 0
    exemption = rules.regime(result.regime).slabs_for_age(
        person.age_in(result.year) if person.resident else 0)[0][0]
    if late and result.gross_total_income > exemption:
        late_fee = 1000 if result.total_income <= 500000 else 5000
    return Settlement(
        tax=result.total_tax, interest_234a=round_rupee(interest_a),
        interest_234b=round_rupee(interest_b), interest_234c=round_rupee(interest_c),
        late_fee=late_fee, taxes_paid=round_rupee(taxes.total), due_date=due_date,
        filed_on=filed_on)


def advance_tax_schedule(person: Taxpayer, result: TaxResult, tds=0) -> List[dict]:
    """
    Advance tax instalments: by when, and how much in total should be paid by then.

    tds: tax that will be deducted during the year. Empty if no advance tax is due.
    """
    rules = get_rules(result.year)
    tds = to_money("TDS", tds)
    if not _pays_advance_tax(person, result, tds):
        return []
    instalments = _instalments(rules)
    if _only_presumptive(person):
        instalments = instalments[-1:]
    paid = 0
    schedule = []
    for due, share, _, _ in instalments:
        total = round_rupee((result.total_tax - tds) * share)
        schedule.append({"due": due, "pay": total - paid, "total_by_then": total})
        paid = total
    return schedule
