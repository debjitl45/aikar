"""Works out the tax for a year from everything in a Taxpayer."""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from decimal import Decimal
from typing import Dict, List, Optional

from aikar._validation import round_rupee, round_to_ten
from aikar.deductions import allowed_deductions
from aikar.exceptions import AikarException
from aikar.forms import why_not_simple
from aikar.gains import SaleGain, sale_gain
from aikar.hra import hra_exempt_part
from aikar.models import ZERO, Business, HouseProperty, Loss, Taxpayer, _choice
from aikar.rules import YearRules, financial_year, get_rules, slab_tax

DEFAULT_YEAR = "2025-26"
SELF_OCCUPIED_INTEREST_CAP = 200000
HOUSE_LOSS_CAP = 200000
AGRICULTURAL_EXEMPT = 5000
INDEXED_RATE = Decimal("0.20")
CAPPED_SURCHARGE = Decimal("0.15")
# Surcharge above this ignores dividends and gains under sections 111A, 112 and 112A
SURCHARGE_ON_OTHER_INCOME_FROM = 20000000
GAIN_SECTIONS = ("111A", "112", "112A")
SURCHARGE_CAPPED = GAIN_SECTIONS + ("115A",)
SECTION_LABELS = {
    "111A": "Short-term gains on listed shares and equity funds",
    "112": "Long-term gains on other assets",
    "112A": "Long-term gains on listed shares and equity funds",
    "115BBH": "Crypto and other virtual digital assets",
    "115BB": "Lottery, game and online gaming winnings",
    "115A": "Dividends of a non-resident",
}


def format_inr(amount) -> str:
    """12345678 -> '₹1,23,45,678'."""
    amount = round_rupee(amount)
    digits = str(abs(amount))
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    return ("-" if amount < 0 else "") + "₹" + ",".join(groups + [tail])


@dataclass
class Step:
    """One line of the working."""
    label: str
    amount: int
    note: str = ""


@dataclass
class SpecialIncome:
    """Income taxed at its own rate instead of slab rates."""
    section: str
    rate: Decimal
    amount: Decimal
    indexed: Optional[Decimal] = None  # indexed gain, for property that can use the 20% option
    exempt_limit: int = 0
    taxable: Decimal = ZERO  # after the unused basic exemption and the 112A exemption
    tax: Decimal = ZERO

    @property
    def expected_rate(self) -> Decimal:
        if self.indexed is None or not self.amount:
            return self.rate
        return min(self.rate, INDEXED_RATE * self.indexed / self.amount)


@dataclass
class TaxResult:
    """
    The tax for one year in one regime. Amounts are whole rupees.

    heads: income by head before losses are set off, so a head can be negative.
    total_tax: tax with surcharge and cess, after rebate and foreign tax credit.
    losses_carried_forward: what can be used in later years. Losses other than house property need
        a return filed by the due date.
    steps: the working, line by line. assumptions: choices aikar made that you should check.
    """
    year: str
    regime: str
    heads: Dict[str, int]
    gross_total_income: int
    deductions: Dict[str, int]
    total_income: int
    special_income: List[SpecialIncome]
    slab_income: int
    slab_tax: int
    special_tax: int
    rebate: int
    surcharge: int
    cess: int
    foreign_tax_credit: int
    total_tax: int
    gains: List[SaleGain] = field(default_factory=list)
    losses_carried_forward: List[Loss] = field(default_factory=list)
    steps: List[Step] = field(default_factory=list)
    assumptions: List[str] = field(default_factory=list)

    @property
    def effective_rate(self) -> float:
        """Total tax as a share of total income."""
        return self.total_tax / self.total_income if self.total_income else 0.0

    def to_dict(self) -> dict:
        """Plain values, ready for JSON."""
        return {
            "year": self.year,
            "regime": self.regime,
            "heads": dict(self.heads),
            "gross_total_income": self.gross_total_income,
            "deductions": dict(self.deductions),
            "total_income": self.total_income,
            "slab_income": self.slab_income,
            "special_income": [
                {"section": s.section, "rate": float(s.rate), "amount": round_rupee(s.amount),
                 "taxable": round_rupee(s.taxable), "tax": round_rupee(s.tax)}
                for s in self.special_income],
            "slab_tax": self.slab_tax,
            "special_tax": self.special_tax,
            "rebate": self.rebate,
            "surcharge": self.surcharge,
            "cess": self.cess,
            "foreign_tax_credit": self.foreign_tax_credit,
            "total_tax": self.total_tax,
            "effective_rate": round(self.effective_rate, 4),
            "gains": [gain.to_dict() for gain in self.gains],
            "losses_carried_forward": [
                {"kind": loss.kind, "year": loss.year, "amount": round_rupee(loss.amount)}
                for loss in self.losses_carried_forward],
            "steps": [{"label": s.label, "amount": s.amount, "note": s.note} for s in self.steps],
            "assumptions": list(self.assumptions),
        }

    def explain(self) -> str:
        """The working as text."""
        width = max(len(step.label) for step in self.steps)
        lines = [f"Financial year {self.year}, {self.regime} regime", ""]
        for step in self.steps:
            note = f"   {step.note}" if step.note else ""
            lines.append(f"{step.label:<{width}}  {format_inr(step.amount):>16}{note}")
        if self.losses_carried_forward:
            lines += ["", "Losses to carry forward"]
            lines += [f"  {loss.kind.replace('_', ' ')} ({loss.year}): {format_inr(loss.amount)}"
                      for loss in self.losses_carried_forward]
        if self.assumptions:
            lines += ["", "Please check"] + [f"  - {text}" for text in self.assumptions]
        return "\n".join(lines)


def business_income(business: Business) -> Decimal:
    if not business.presumptive:
        return business.profit
    receipts = business.digital_receipts + business.cash_receipts
    mostly_digital = business.cash_receipts <= receipts * Decimal("0.05")
    if business.kind == "44AD":
        limit = 30000000 if mostly_digital else 20000000
        least = (business.digital_receipts * Decimal("0.06")
                 + business.cash_receipts * Decimal("0.08"))
    else:
        limit = 7500000 if mostly_digital else 5000000
        least = receipts / 2
    if receipts > limit:
        raise AikarException(
            f"Receipts are over the section {business.kind} limit of {format_inr(limit)}. "
            "Enter the actual profit with kind='regular'.")
    return max(least, business.profit or ZERO)


@dataclass
class HouseIncome:
    house: HouseProperty
    annual_value: Decimal  # your share, after municipal taxes
    standard_deduction: Decimal
    interest: Decimal

    @property
    def income(self) -> Decimal:
        return self.annual_value - self.standard_deduction - self.interest


def house_incomes(houses: List[HouseProperty], regime: str, notes: list) -> List[HouseIncome]:
    self_occupied = sum(house.use == "self_occupied" for house in houses)
    if self_occupied > 2:
        raise AikarException("Only two houses can be self-occupied. Enter the others as 'let_out' "
                             "with the rent they could earn.")
    interest_left = Decimal(SELF_OCCUPIED_INTEREST_CAP if regime == "old" else 0)
    incomes = []
    for house in houses:
        if house.use == "self_occupied":
            interest = min(house.loan_interest, interest_left)
            interest_left -= interest
            incomes.append(HouseIncome(house, ZERO, ZERO, interest))
        else:
            if house.municipal_taxes > house.rent:
                notes.append("Municipal taxes were more than the rent, so they were limited to it.")
            value = max(ZERO, house.rent - house.municipal_taxes) * house.share
            incomes.append(HouseIncome(house, value, value * Decimal("0.3"), house.loan_interest))
    return incomes


def salary_income(person: Taxpayer, rules: YearRules, regime: str) -> Dict[str, Decimal]:
    """Gross salary, exempt allowances, standard deduction, professional tax and the net figure."""
    gross = sum((s.gross for s in person.salaries), ZERO)
    exempt = professional_tax = ZERO
    for salary in person.salaries:
        part = salary.exempt_allowances
        if regime == "old":
            part += (hra_exempt_part(salary, rules.year) + salary.lta_exempt
                     + salary.old_regime_allowances)
            professional_tax += salary.professional_tax
        exempt += min(part, salary.gross)
    net = gross - exempt
    standard = min(Decimal(rules.regime(regime).standard_deduction), net)
    professional_tax = min(professional_tax, net - standard)
    return {"gross": gross, "exempt": exempt, "standard_deduction": standard,
            "professional_tax": professional_tax, "income": net - standard - professional_tax}


class _Income:
    """Income being worked on: slab-rate amounts by head, and special-rate items."""

    def __init__(self, slab: Dict[str, Decimal], special: List[SpecialIncome], slab_gains_first):
        self.slab = slab
        self.special = special
        self.slab_gains_first = slab_gains_first

    def absorb(self, loss: Decimal, heads=(), sections=()) -> Decimal:
        """Set a loss against slab-rate heads, then special-rate gains. Returns what is left."""
        for head in heads:
            used = min(loss, max(ZERO, self.slab[head]))
            self.slab[head] -= used
            loss -= used
        # Use the loss where it saves the most tax; 112A last because of its yearly exemption
        items = [item for item in self.special if item.section in sections]
        for item in sorted(items, key=lambda i: (i.section == "112A", -i.expected_rate)):
            used = min(loss, item.amount)
            item.amount -= used
            if item.indexed is not None:
                item.indexed = max(ZERO, item.indexed - used)
            loss -= used
        return loss

    def absorb_short_term(self, loss: Decimal) -> Decimal:
        if self.slab_gains_first:
            return self.absorb(self.absorb(loss, heads=("gains",)), sections=GAIN_SECTIONS)
        return self.absorb(self.absorb(loss, sections=GAIN_SECTIONS), heads=("gains",))

    def absorb_long_term(self, loss: Decimal) -> Decimal:
        return self.absorb(loss, sections=("112", "112A"))


@dataclass
class _TaxLines:
    slab_tax: Decimal
    special: List[SpecialIncome]
    surcharge: Decimal
    relief: Decimal = ZERO

    @property
    def special_tax(self) -> Decimal:
        return sum((item.tax for item in self.special), ZERO)

    @property
    def total(self) -> Decimal:
        return self.slab_tax + self.special_tax + self.surcharge


class _Rates:
    """Turns income into tax for one person, year and regime."""

    def __init__(self, person: Taxpayer, rules: YearRules, regime: str):
        self.limits = rules.regime(regime)
        age = person.age_in(rules.year) if person.resident else 0
        self.slabs = self.limits.slabs_for_age(age)
        self.basic_exemption = Decimal(self.slabs[0][0])
        self.resident = person.resident
        self.agricultural = person.other.agricultural

    def tax(self, slab_income: Decimal, special: List[SpecialIncome]):
        """Tax before rebate and surcharge."""
        base = slab_tax(slab_income, self.slabs)
        if self.agricultural > AGRICULTURAL_EXEMPT and slab_income > self.basic_exemption:
            base = (slab_tax(slab_income + self.agricultural, self.slabs)
                    - slab_tax(self.basic_exemption + self.agricultural, self.slabs))
        # Residents can use what is left of the basic exemption against these gains
        spare = max(ZERO, self.basic_exemption - slab_income) if self.resident else ZERO
        exempt_112a = Decimal(max((item.exempt_limit for item in special), default=0))
        items = []
        for item in sorted(special, key=lambda i: (i.section == "112A", -i.expected_rate)):
            taxable, indexed = item.amount, item.indexed
            if item.section in GAIN_SECTIONS:
                used = min(spare, taxable)
                spare -= used
                if item.section == "112A":
                    exempt = min(exempt_112a, taxable - used)
                    exempt_112a -= exempt
                    used += exempt
                taxable -= used
                indexed = None if indexed is None else max(ZERO, indexed - used)
            tax = taxable * item.rate
            if indexed is not None:
                tax = min(tax, indexed * INDEXED_RATE)
            items.append(replace(item, taxable=taxable, tax=tax))
        return base, items

    def tax_with_surcharge(self, slab_income, special, dividends) -> _TaxLines:
        base, items = self.tax(slab_income, special)
        total, other = _totals(slab_income, special, dividends)
        rate = capped_rate = ZERO
        for threshold, band_rate in self.limits.surcharge:
            if threshold < SURCHARGE_ON_OTHER_INCOME_FROM:
                if total > threshold:
                    rate = capped_rate = band_rate
            elif other > threshold:
                rate = band_rate
        capped_tax = sum((i.tax for i in items if i.section in SURCHARGE_CAPPED), ZERO)
        if slab_income:
            capped_tax += base * dividends / slab_income
        all_tax = base + sum((i.tax for i in items), ZERO)
        surcharge = (all_tax - capped_tax) * rate + capped_tax * min(capped_rate, CAPPED_SURCHARGE)
        return _TaxLines(base, items, surcharge)

    def with_marginal_relief(self, slab_income, special, dividends) -> _TaxLines:
        """Crossing a surcharge threshold cannot cost more than the income earned above it."""
        lines = self.tax_with_surcharge(slab_income, special, dividends)
        total, other = _totals(slab_income, special, dividends)
        most_payable = lines.total
        for threshold, _ in self.limits.surcharge:
            whole_income = threshold < SURCHARGE_ON_OTHER_INCOME_FROM
            excess = (total if whole_income else other) - threshold
            if excess > 0:
                at_threshold = self.tax_with_surcharge(
                    *_reduce_income(slab_income, special, dividends, excess, whole_income))
                most_payable = min(most_payable, at_threshold.total + excess)
        lines.relief = lines.total - most_payable
        lines.surcharge -= lines.relief
        return lines


def _totals(slab_income, special, dividends):
    """Total income, and the part of it whose surcharge is not capped at 15%."""
    total = slab_income + sum((item.amount for item in special), ZERO)
    capped = dividends + sum((i.amount for i in special if i.section in SURCHARGE_CAPPED), ZERO)
    return total, total - capped


def _reduce_income(slab_income, special, dividends, excess, whole_income):
    """
    Take income off the top: slab-rate income first, then the lowest-taxed special income.
    Dividends and gains are left alone unless whole_income is set.
    """
    from_slab = min(excess, slab_income if whole_income else slab_income - dividends)
    slab_income -= from_slab
    excess -= from_slab
    items = []
    for item in sorted(special, key=lambda i: i.rate):
        used = ZERO
        if whole_income or item.section not in SURCHARGE_CAPPED:
            used = min(excess, item.amount)
        excess -= used
        items.append(replace(
            item, amount=item.amount - used,
            indexed=None if item.indexed is None else max(ZERO, item.indexed - used)))
    return slab_income, items, min(dividends, slab_income)


def compute_tax(person: Taxpayer, year: str = DEFAULT_YEAR, regime: str = "new") -> TaxResult:
    """
    Income tax for a financial year, e.g. compute_tax(person, "2025-26", "old").

    Sales in other years are an error, so filter them first (Matched.sales_in does this).
    """
    _choice("Regime", regime, ("new", "old"))
    rules = get_rules(year)
    # Losses can be used in more than one order. Work it out both ways and keep the lower tax.
    results = [_compute(person, rules, regime, slab_first) for slab_first in (True, False)]
    return min(results, key=lambda result: result.total_tax)


def _compute(person: Taxpayer, rules: YearRules, regime: str, slab_gains_first: bool) -> TaxResult:
    notes: List[str] = []
    steps: List[Step] = []
    limits = rules.regime(regime)
    old = regime == "old"

    # Salary
    salary = salary_income(person, rules, regime)
    if person.salaries:
        steps.append(Step("Salary", round_rupee(salary["gross"])))
        for key, label in (("exempt", "Less exempt allowances"),
                           ("standard_deduction", "Less standard deduction"),
                           ("professional_tax", "Less professional tax")):
            if salary[key]:
                steps.append(Step(label, -round_rupee(salary[key])))
        for item in person.salaries:
            if not old and (item.hra or item.lta_exempt or item.old_regime_allowances):
                notes.append("HRA, LTA and similar allowances are taxed in the new regime.")
                break

    # House property
    house = sum((h.income for h in house_incomes(person.houses, regime, notes)), ZERO)
    if person.houses:
        steps.append(_head_step("House property", house))
        if not old and any(h.use == "self_occupied" and h.loan_interest for h in person.houses):
            notes.append("Loan interest on a self-occupied house does not count in the new regime.")

    # Business
    if not person.resident and any(b.presumptive for b in person.businesses):
        raise AikarException("Sections 44AD and 44ADA are only for residents.")
    speculative = sum((business_income(b) for b in person.businesses if b.kind == "speculative"),
                      ZERO)
    business = sum((business_income(b) for b in person.businesses if b.kind != "speculative"), ZERO)
    if any(b.kind != "speculative" for b in person.businesses):
        steps.append(_head_step("Business or profession", business))
    if any(b.kind == "speculative" for b in person.businesses):
        steps.append(_head_step("Speculative business", speculative))

    # Capital gains
    gains = []
    for sale in person.sales:
        if financial_year(sale.sold_on) != rules.year:
            raise AikarException(f"The sale on {sale.sold_on} is not in {rules.year}.")
        gains.append(sale_gain(sale, indexation_choice=person.resident))
    short_loss = long_loss = slab_gains = buyback_dividend = ZERO
    special: List[SpecialIncome] = []
    crypto_loss = False
    for gain in gains:
        notes.extend(note for note in gain.notes if note not in notes)
        buyback_dividend += gain.dividend
        if gain.rule.section == "115BBH" and gain.gain < 0:
            crypto_loss = True
        elif gain.gain < 0:
            if gain.rule.long_term:
                long_loss -= gain.gain
            else:
                short_loss -= gain.gain
        elif gain.gain > 0 and gain.rule.section == "slab":
            slab_gains += gain.gain
        elif gain.gain > 0:
            _add_special(special, SpecialIncome(gain.rule.section, gain.rule.rate, gain.gain,
                                                gain.indexed_gain, gain.rule.exempt_limit))
    if crypto_loss:
        notes.append("A loss on crypto cannot be set against anything, even other crypto gains.")
    gains_head = slab_gains + sum((i.amount for i in special), ZERO) - short_loss - long_loss
    if person.sales:
        steps.append(_head_step("Capital gains", gains_head))

    # Other sources
    other = person.other
    dividends = other.dividends + buyback_dividend
    if person.resident:
        interest_cap = dividends * rules.dividend_interest_rate
        if other.dividend_interest > interest_cap:
            notes.append(f"Interest deducted from dividends was limited to {format_inr(interest_cap)}.")
        dividends -= min(other.dividend_interest, interest_cap)
    elif dividends:
        special.append(SpecialIncome("115A", Decimal("0.20"), dividends))
    family_pension = other.family_pension - min(
        other.family_pension / 3, Decimal(limits.family_pension_cap))
    slab_other = (other.savings_interest + other.deposit_interest + family_pension + other.other)
    if other.winnings:
        special.append(SpecialIncome("115BB", Decimal("0.30"), other.winnings))
    other_head = slab_other + dividends + other.winnings
    if other_head:
        steps.append(Step("Other sources", round_rupee(other_head)))

    heads = {"salary": salary["income"], "house_property": house,
             "business": business + speculative, "capital_gains": gains_head, "other": other_head}

    # Set off this year's losses
    income = _Income(
        {"salary": salary["income"], "house": max(ZERO, house), "business": max(ZERO, business),
         "speculative": max(ZERO, speculative), "gains": slab_gains, "other": slab_other,
         "dividends": dividends if person.resident else ZERO},
        special, slab_gains_first)
    long_loss = income.absorb_long_term(long_loss)
    short_loss = income.absorb_short_term(short_loss)
    before = _sum_income(income)
    business_loss = max(ZERO, -business)
    business_loss = income.absorb(
        business_loss, ("speculative", "business", "house", "other", "dividends", "gains"),
        GAIN_SECTIONS)
    house_loss = max(ZERO, -house)
    if old:
        usable = min(house_loss, Decimal(HOUSE_LOSS_CAP))
        house_loss -= usable - income.absorb(
            usable, ("salary", "business", "speculative", "other", "dividends", "gains"),
            GAIN_SECTIONS)
    elif house_loss:
        notes.append(
            f"The house property loss of {format_inr(house_loss)} was not used or carried forward: "
            "the new regime does not allow it against other income, and advice differs on whether "
            "it can be carried forward.")
        house_loss = ZERO

    # Set off losses from earlier years, oldest first
    carried = []
    for loss in sorted(person.losses, key=lambda item: item.year):
        if not loss.usable_in(rules.year):
            notes.append(f"Ignored a {loss.kind.replace('_', ' ')} loss from {loss.year}: it is "
                         "too old, or not from an earlier year.")
            continue
        if loss.kind == "short_term":
            left = income.absorb_short_term(loss.amount)
        elif loss.kind == "long_term":
            left = income.absorb_long_term(loss.amount)
        else:
            left = income.absorb(loss.amount, {
                "house_property": ("house",), "business": ("business", "speculative"),
                "speculative": ("speculative",)}[loss.kind])
        if left:
            carried.append(Loss(loss.kind, loss.year, left))
    for kind, amount in (("house_property", house_loss), ("business", business_loss),
                         ("speculative", max(ZERO, -speculative)), ("short_term", short_loss),
                         ("long_term", long_loss)):
        if amount:
            carried.append(Loss(kind, rules.year, amount))
    carried = [loss for loss in carried if int(rules.year[:4]) + 1 - int(loss.year[:4])
               <= (4 if loss.kind == "speculative" else 8)]
    if any(loss.kind != "house_property" and loss.year == rules.year for loss in carried):
        notes.append("To carry this year's losses forward, file the return by the due date.")
    losses_used = before - _sum_income(income)
    if losses_used:
        steps.append(Step("Less losses set off", -round_rupee(losses_used),
                          "against other income, and from earlier years"))

    # Total income
    special = [item for item in income.special if item.amount]
    special_total = sum((item.amount for item in special), ZERO)
    slab_income = sum(income.slab.values(), ZERO)
    gross_total = slab_income + special_total
    steps.append(Step("Gross total income", round_rupee(gross_total)))
    deductions = allowed_deductions(person, rules, regime, slab_income, notes)
    for section, amount in deductions.items():
        steps.append(Step(f"Less {section}", -round_rupee(amount)))
    slab_income -= sum(deductions.values(), ZERO)
    total_income = round_to_ten(slab_income + special_total)
    if slab_income:
        slab_income = max(ZERO, total_income - special_total)
    steps.append(Step("Total income", total_income))

    # Tax
    rates = _Rates(person, rules, regime)
    lines = rates.with_marginal_relief(
        slab_income, special, min(income.slab["dividends"], slab_income))
    steps.append(Step("Tax at slab rates", round_rupee(lines.slab_tax),
                      f"on {format_inr(slab_income)}"))
    for item in lines.special:
        if item.section == "112" and item.tax < item.taxable * item.rate:
            note = "20% on the indexed gain, which is lower"
        else:
            note = f"{float(item.rate * 100):g}% on {format_inr(item.taxable)}"
        steps.append(Step(f"{SECTION_LABELS[item.section]} ({item.section})",
                          round_rupee(item.tax), note))
    simple_form = not why_not_simple(person, total_income, lines.special, gains, carried)
    rebate = _rebate(person, limits, regime, total_income, lines, simple_form, notes)
    if rebate:
        steps.append(Step("Less rebate (87A)", -round_rupee(rebate)))
    if lines.surcharge:
        steps.append(Step("Surcharge", round_rupee(lines.surcharge),
                          "after marginal relief" if lines.relief else ""))
        if special and lines.relief:
            notes.append("For relief from surcharge just above a threshold, slab-rate income is "
                         "treated as the last income earned.")
    tax_and_surcharge = lines.total - rebate
    cess = tax_and_surcharge * rules.cess
    steps.append(Step("Health and education cess (4%)", round_rupee(cess)))
    total_tax = tax_and_surcharge + cess
    credit = _foreign_tax_credit(person, total_income, total_tax, notes)
    if credit:
        steps.append(Step("Less foreign tax credit", -round_rupee(credit)))
    steps.append(Step("Total tax", round_rupee(total_tax - credit)))

    if not person.resident:
        notes.append("Rates under tax treaties and the special rates for non-residents "
                     "(sections 115C to 115I) are not applied, except 20% on dividends.")

    return TaxResult(
        year=rules.year, regime=regime,
        heads={name: round_rupee(amount) for name, amount in heads.items()},
        gross_total_income=round_rupee(gross_total),
        deductions={section: round_rupee(amount) for section, amount in deductions.items()},
        total_income=total_income, special_income=lines.special,
        slab_income=round_rupee(slab_income), slab_tax=round_rupee(lines.slab_tax),
        special_tax=round_rupee(lines.special_tax), rebate=round_rupee(rebate),
        surcharge=round_rupee(lines.surcharge), cess=round_rupee(cess),
        foreign_tax_credit=round_rupee(credit), total_tax=round_rupee(total_tax - credit),
        gains=gains, losses_carried_forward=carried, steps=steps, assumptions=notes)


def _head_step(label: str, amount: Decimal) -> Step:
    return Step(label, round_rupee(amount), "loss, not added here" if amount < 0 else "")


def _add_special(special: List[SpecialIncome], new: SpecialIncome):
    """Add to an item taxed the same way. Property with an indexed gain stays separate."""
    for item in special:
        same_tax = (item.section, item.rate) == (new.section, new.rate)
        if same_tax and item.indexed is None and new.indexed is None:
            item.amount += new.amount
            return
    special.append(new)


def _sum_income(income: _Income) -> Decimal:
    return sum(income.slab.values(), ZERO) + sum((i.amount for i in income.special), ZERO)


def _rebate(person, limits, regime, total_income, lines, simple_form, notes) -> Decimal:
    """Section 87A: resident individuals only."""
    if not person.resident or person.kind != "individual":
        return ZERO
    if regime == "old":
        if total_income > limits.rebate_income_limit:
            return ZERO
        rebatable = lines.slab_tax + sum(
            (i.tax for i in lines.special if i.section != "112A"), ZERO)
        return min(rebatable, Decimal(limits.rebate_max))

    def rebate_on(income):
        if income <= limits.rebate_income_limit:
            return min(lines.slab_tax, Decimal(limits.rebate_max))
        return max(ZERO, lines.slab_tax - (income - limits.rebate_income_limit))

    # The department's checks leave gains on shares out of the income limit in ITR-1 (rule 191 for
    # AY 2026-27) and ITR-4 (rule 227), but not in ITR-2 (rule 484) or ITR-3 (rule 988)
    shares = sum((item.amount for item in lines.special if item.section == "112A"), ZERO)
    rebate = rebate_on(total_income)
    without_shares = rebate_on(total_income - shares)
    if rebate != without_shares:
        limit = format_inr(limits.rebate_income_limit)
        if simple_form:
            rebate = without_shares
            notes.append(f"Tax-free gains on shares were left out of the rebate's {limit} income "
                         "limit, as the department does in ITR-1 and ITR-4.")
        else:
            notes.append(f"All gains on shares count towards the rebate's {limit} income limit, as "
                         "the department does in ITR-2 and ITR-3.")
    if lines.special_tax and lines.slab_tax and (
            rebate or total_income - sum(i.amount for i in lines.special)
            <= limits.rebate_income_limit):
        notes.append("The new regime's rebate was applied only to tax at slab rates, and gains "
                     "count towards its income limit. Some tribunals have ruled more generously.")
    return rebate


def _foreign_tax_credit(person, total_income, total_tax, notes) -> Decimal:
    if not person.foreign or not total_income:
        return ZERO
    if not person.resident:
        notes.append("Ignored foreign tax: the credit is only for residents.")
        return ZERO
    average_rate = total_tax / total_income
    credit = sum((min(f.tax_paid, f.income * average_rate) for f in person.foreign), ZERO)
    notes.append("Foreign tax credit is the lower of the tax paid abroad and Indian tax at your "
                 "average rate. File Form 67 to claim it. A treaty can set a lower limit.")
    return min(credit, total_tax)


@dataclass
class RegimeComparison:
    """best is 'new' or 'old'. saving is how much less tax it costs."""
    new: TaxResult
    old: TaxResult

    @property
    def best(self) -> str:
        return "old" if self.old.total_tax < self.new.total_tax else "new"

    @property
    def saving(self) -> int:
        return abs(self.old.total_tax - self.new.total_tax)

    def to_dict(self) -> dict:
        return {"best": self.best, "saving": self.saving, "new": self.new.to_dict(),
                "old": self.old.to_dict()}


def compare_regimes(person: Taxpayer, year: str = DEFAULT_YEAR) -> RegimeComparison:
    """Tax in both regimes. If they cost the same, best is 'new', the default regime."""
    return RegimeComparison(compute_tax(person, year, "new"), compute_tax(person, year, "old"))
