"""What you tell aikar about a person: income, sales, deductions and earlier losses.

All amounts are rupees for the whole year unless a field says otherwise.
"""
from __future__ import annotations

import difflib
from dataclasses import dataclass, field, fields
from datetime import date
from decimal import Decimal
from typing import List, Optional, Tuple

from aikar._validation import to_date, to_money
from aikar.assets import normalise_asset
from aikar.exceptions import AikarException

ZERO = Decimal(0)


def _choice(name, value, choices):
    if value not in choices:
        raise AikarException(f"{name} must be one of: {', '.join(repr(c) for c in choices)}.")


def _as_list(value, kind):
    items = [] if value is None else list(value) if isinstance(value, (list, tuple)) else [value]
    for item in items:
        if not isinstance(item, kind):
            raise AikarException(f"Expected {kind.__name__}, got {type(item).__name__}.")
    return items


class _Input:
    """Cleans amounts and dates after the dataclass sets them, and builds from plain dicts."""
    _money: Tuple[str, ...] = ()
    _nested: dict = {}

    def _clean_money(self):
        for name in self._money:
            value = getattr(self, name)
            if value is not None:
                setattr(self, name, to_money(f"{type(self).__name__}.{name}", value))

    @classmethod
    def from_dict(cls, data: dict):
        """Build from a plain dict, such as parsed JSON. Unknown keys are an error."""
        if not isinstance(data, dict):
            raise AikarException(f"{cls.__name__} needs a set of named values.")
        known = [f.name for f in fields(cls)]
        values = {}
        for key, value in data.items():
            if key not in known:
                close = difflib.get_close_matches(str(key), known, n=1)
                hint = f" Did you mean '{close[0]}'?" if close else f" Use: {', '.join(known)}."
                raise AikarException(f"{cls.__name__} has no '{key}'.{hint}")
            nested = cls._nested.get(key)
            if nested and isinstance(value, dict):
                value = nested.from_dict(value)
            elif nested and isinstance(value, (list, tuple)):
                value = [nested.from_dict(v) if isinstance(v, dict) else v for v in value]
            values[key] = value
        try:
            return cls(**values)
        except TypeError as error:
            raise AikarException(f"{cls.__name__}: {error}") from None


@dataclass
class Salary(_Input):
    """
    Salary or pension from one employer.

    gross: everything the employer paid, before any exemption. Includes HRA, perquisites and the
        employer's NPS contribution.
    basic: basic salary + dearness allowance. Needed for HRA and employer NPS.
    hra, rent_paid: HRA received and rent paid. For rent or a city that changed during the year,
        work out hra_exempt with aikar.hra_exemption() for each period and pass the sum instead.
    city: city of the rented house. Decides whether 50% or 40% of basic is used.
    lta_exempt: the exempt part of leave travel allowance.
    exempt_allowances: exempt in both regimes, e.g. gratuity, leave encashment, travel on duty.
    old_regime_allowances: exempt only in the old regime, e.g. children's education allowance.
    """
    gross: Decimal
    basic: Optional[Decimal] = None
    hra: Decimal = ZERO
    rent_paid: Decimal = ZERO
    city: str = ""
    hra_exempt: Optional[Decimal] = None
    lta_exempt: Decimal = ZERO
    exempt_allowances: Decimal = ZERO
    old_regime_allowances: Decimal = ZERO
    professional_tax: Decimal = ZERO
    employer_nps: Decimal = ZERO
    government: bool = False
    employer: str = ""

    _money = ("gross", "basic", "hra", "rent_paid", "hra_exempt", "lta_exempt",
              "exempt_allowances", "old_regime_allowances", "professional_tax", "employer_nps")

    def __post_init__(self):
        self._clean_money()
        if self.basic is None and (self.employer_nps or (self.hra and self.rent_paid)):
            raise AikarException("Salary.basic is needed to work out HRA and employer NPS.")
        parts = (self.basic or ZERO) + self.hra + self.employer_nps
        if parts > self.gross:
            raise AikarException("Salary.gross must include basic, HRA and employer NPS.")


@dataclass
class HouseProperty(_Input):
    """
    One house. use: 'self_occupied' (also a house kept empty for you) or 'let_out'.

    rent, municipal_taxes: for the whole house. loan_interest: only the interest you paid.
    share: your share of the house, e.g. 0.5 for a house owned equally by two people.
    """
    use: str = "self_occupied"
    rent: Decimal = ZERO
    municipal_taxes: Decimal = ZERO
    loan_interest: Decimal = ZERO
    share: Decimal = Decimal(1)

    _money = ("rent", "municipal_taxes", "loan_interest", "share")

    def __post_init__(self):
        self._clean_money()
        _choice("HouseProperty.use", self.use, ("self_occupied", "let_out"))
        if not 0 < self.share <= 1:
            raise AikarException("HouseProperty.share must be more than 0 and at most 1.")
        if self.use == "self_occupied" and (self.rent or self.municipal_taxes):
            raise AikarException("A self-occupied house has no rent or municipal tax. "
                                 "Use use='let_out'.")


@dataclass
class Business(_Input):
    """
    Income from a business or profession.

    kind 'regular' (default) or 'speculative' (intraday share trading): give profit, which can be
        negative. Futures and options count as regular.
    kind '44AD' (small business) or '44ADA' (listed professions): give digital_receipts and
        cash_receipts. The taxable profit is a fixed share of them, or profit if that is higher.
    """
    kind: str = "regular"
    profit: Optional[Decimal] = None
    digital_receipts: Decimal = ZERO
    cash_receipts: Decimal = ZERO
    name: str = ""

    _money = ("digital_receipts", "cash_receipts")

    def __post_init__(self):
        self._clean_money()
        _choice("Business.kind", self.kind, ("regular", "speculative", "44AD", "44ADA"))
        if self.profit is not None:
            self.profit = to_money("Business.profit", self.profit, allow_negative=True)
        receipts = self.digital_receipts + self.cash_receipts
        if self.presumptive:
            if not receipts:
                raise AikarException(f"Business receipts are needed for section {self.kind}.")
            if self.profit is not None and self.profit > receipts:
                raise AikarException("Business.profit cannot be more than the receipts.")
        elif self.profit is None:
            raise AikarException("Business.profit is needed.")

    @property
    def presumptive(self) -> bool:
        return self.kind in ("44AD", "44ADA")


@dataclass
class OtherIncome(_Input):
    """
    Income from other sources.

    dividend_interest: interest on money borrowed to buy the shares.
    winnings: lottery, game shows and online games, taxed at a flat 30%.
    agricultural: exempt, but it can raise the rate on your other income.
    """
    savings_interest: Decimal = ZERO
    deposit_interest: Decimal = ZERO
    dividends: Decimal = ZERO
    dividend_interest: Decimal = ZERO
    family_pension: Decimal = ZERO
    winnings: Decimal = ZERO
    other: Decimal = ZERO
    agricultural: Decimal = ZERO

    _money = ("savings_interest", "deposit_interest", "dividends", "dividend_interest",
              "family_pension", "winnings", "other", "agricultural")

    def __post_init__(self):
        self._clean_money()


@dataclass
class Reinvestment(_Input):
    """
    Money put back after a sale to save tax on the gain.

    section '54' (sold a home, bought a home), '54F' (sold anything else, bought a home) or
    '54EC' (sold land or a building, bought specified bonds). Money kept in the Capital Gains
    Account Scheme counts. on: date of the purchase, checked against the time limit if given.
    """
    section: str
    amount: Decimal
    on: Optional[date] = None

    _money = ("amount",)

    def __post_init__(self):
        self._clean_money()
        _choice("Reinvestment.section", self.section, ("54", "54F", "54EC"))
        if self.on is not None:
            self.on = to_date("Reinvestment.on", self.on)


@dataclass
class Sale(_Input):
    """
    One sale of something bought on one date. For many trades, see aikar.match_fifo().

    cost, proceeds: total amounts. expenses: brokerage and other selling costs, but not STT.
    improvements: (date, amount) pairs spent on a property.
    fair_value_2018: total value on 31 January 2018, for shares and equity funds bought before
        1 February 2018 (the highest price that day, or the fund's NAV).
    stt_paid: False for listed shares sold off the exchange.
    buyback: the company bought the shares back.
    sgb_redemption: 'maturity' or 'early' if the RBI redeemed a gold bond. None if you sold it.
    original_subscriber: False if you bought the gold bond from someone else.
    """
    asset: str
    bought_on: date
    sold_on: date
    cost: Decimal
    proceeds: Decimal
    expenses: Decimal = ZERO
    name: str = ""
    quantity: Optional[Decimal] = None
    improvements: List[Tuple[date, Decimal]] = field(default_factory=list)
    fair_value_2018: Optional[Decimal] = None
    stt_paid: bool = True
    reinvested: List[Reinvestment] = field(default_factory=list)
    buyback: bool = False
    sgb_redemption: Optional[str] = None
    original_subscriber: bool = True

    _money = ("cost", "proceeds", "expenses", "quantity", "fair_value_2018")
    _nested = {"reinvested": Reinvestment}

    def __post_init__(self):
        self._clean_money()
        self.asset = normalise_asset(self.asset)
        self.bought_on = to_date("Sale.bought_on", self.bought_on)
        self.sold_on = to_date("Sale.sold_on", self.sold_on)
        if self.sold_on < self.bought_on:
            raise AikarException("Sale.sold_on cannot be before Sale.bought_on.")
        self.improvements = [
            (to_date("Improvement date", on), to_money("Improvement amount", amount))
            for on, amount in self.improvements]
        self.reinvested = _as_list(self.reinvested, Reinvestment)
        if self.sgb_redemption is not None:
            _choice("Sale.sgb_redemption", self.sgb_redemption, ("maturity", "early"))
            if self.asset != "sgb":
                raise AikarException("Sale.sgb_redemption is only for asset 'sgb'.")
        if self.buyback and self.asset not in ("equity", "unlisted shares"):
            raise AikarException("Sale.buyback is only for shares.")


@dataclass
class Donation(_Input):
    """
    A donation under section 80G. percent: 100 or 50, as shown on the receipt.
    limited: True if the receipt says the qualifying limit (10% of income) applies.
    """
    amount: Decimal
    percent: int = 50
    limited: bool = True
    cash: bool = False
    name: str = ""

    _money = ("amount",)

    def __post_init__(self):
        self._clean_money()
        _choice("Donation.percent", self.percent, (50, 100))


@dataclass
class Deductions(_Input):
    """
    Deductions from total income. Enter what you paid; aikar applies the limits.

    Only the employer's NPS contribution, which goes in Salary, counts in the new regime.

    section_80c: PPF, EPF, ELSS, life insurance, tuition fees, home loan principal and so on.
    nps_80ccd1, nps_80ccd1b: your own NPS, inside the 80C limit and in the extra 50,000.
    health_insurance, parents_health_insurance: premiums, plus medical bills of uninsured seniors.
    disabled_dependent (80DD), own_disability (80U): 'normal' (40% or more) or 'severe' (80%).
    disease_treatment: 80DDB, after any insurance refund.
    home_loan_80ee, home_loan_80eea: interest beyond the 2 lakh allowed under section 24(b).
    rent_80gg: yearly rent, if you get no HRA. political_donations: 80GGC, not in cash.
    """
    section_80c: Decimal = ZERO
    nps_80ccd1: Decimal = ZERO
    nps_80ccd1b: Decimal = ZERO
    health_insurance: Decimal = ZERO
    parents_health_insurance: Decimal = ZERO
    parents_are_seniors: bool = False
    disabled_dependent: Optional[str] = None
    disease_treatment: Decimal = ZERO
    patient_is_senior: bool = False
    education_loan_interest: Decimal = ZERO
    home_loan_80ee: Decimal = ZERO
    home_loan_80eea: Decimal = ZERO
    vehicle_loan_80eeb: Decimal = ZERO
    donations: List[Donation] = field(default_factory=list)
    rent_80gg: Decimal = ZERO
    political_donations: Decimal = ZERO
    own_disability: Optional[str] = None

    _money = ("section_80c", "nps_80ccd1", "nps_80ccd1b", "health_insurance",
              "parents_health_insurance", "disease_treatment", "education_loan_interest",
              "home_loan_80ee", "home_loan_80eea", "vehicle_loan_80eeb", "rent_80gg",
              "political_donations")
    _nested = {"donations": Donation}

    def __post_init__(self):
        self._clean_money()
        self.donations = _as_list(self.donations, Donation)
        for name in ("disabled_dependent", "own_disability"):
            _choice(f"Deductions.{name}", getattr(self, name), (None, "normal", "severe"))


LOSS_KINDS = ("house_property", "business", "speculative", "short_term", "long_term")


@dataclass
class Loss(_Input):
    """
    A loss from an earlier year that can still be used. year: when it arose, e.g. '2022-23'.
    kind: 'house_property', 'business', 'speculative', 'short_term' or 'long_term'.
    """
    kind: str
    year: str
    amount: Decimal

    _money = ("amount",)

    def __post_init__(self):
        self._clean_money()
        _choice("Loss.kind", self.kind, LOSS_KINDS)
        first, _, second = str(self.year).partition("-")
        if not (first.isdigit() and len(first) == 4 and second == f"{(int(first) + 1) % 100:02d}"):
            raise AikarException("Loss.year must be a financial year such as '2023-24'.")

    def usable_in(self, year: str) -> bool:
        age = int(year[:4]) - int(self.year[:4])
        return 0 < age <= (4 if self.kind == "speculative" else 8)


@dataclass
class ForeignIncome(_Input):
    """
    Income already taxed abroad, for foreign tax credit. Residents only.

    income: the part of your income above that came from this country. It must also be entered
        under its own heading, e.g. as dividends. tax_paid: in rupees.
    """
    country: str
    income: Decimal
    tax_paid: Decimal

    _money = ("income", "tax_paid")

    def __post_init__(self):
        self._clean_money()


@dataclass
class Taxpayer(_Input):
    """
    A person or Hindu undivided family (HUF).

    Give date_of_birth, or age on the last day of the financial year.
    kind: 'individual' or 'huf'. resident: False for a non-resident.
    director, unlisted_shares, foreign_assets: only affect which ITR form is suggested.
    Every list field also takes a single item.
    """
    age: Optional[int] = None
    date_of_birth: Optional[date] = None
    kind: str = "individual"
    resident: bool = True
    salaries: List[Salary] = field(default_factory=list)
    houses: List[HouseProperty] = field(default_factory=list)
    businesses: List[Business] = field(default_factory=list)
    other: OtherIncome = field(default_factory=OtherIncome)
    sales: List[Sale] = field(default_factory=list)
    deductions: Deductions = field(default_factory=Deductions)
    losses: List[Loss] = field(default_factory=list)
    foreign: List[ForeignIncome] = field(default_factory=list)
    director: bool = False
    unlisted_shares: bool = False
    foreign_assets: bool = False

    _nested = {"salaries": Salary, "houses": HouseProperty, "businesses": Business,
               "other": OtherIncome, "sales": Sale, "deductions": Deductions, "losses": Loss,
               "foreign": ForeignIncome}

    def __post_init__(self):
        _choice("Taxpayer.kind", self.kind, ("individual", "huf"))
        if self.date_of_birth is not None:
            self.date_of_birth = to_date("Taxpayer.date_of_birth", self.date_of_birth)
        elif self.kind == "individual":
            if isinstance(self.age, bool) or not isinstance(self.age, int) or not 0 <= self.age <= 125:
                raise AikarException("Taxpayer needs date_of_birth, or age between 0 and 125.")
        for name in ("salaries", "houses", "businesses", "sales", "losses", "foreign"):
            setattr(self, name, _as_list(getattr(self, name), self._nested[name]))
        for name in ("other", "deductions"):
            if not isinstance(getattr(self, name), self._nested[name]):
                raise AikarException(f"Taxpayer.{name} must be {self._nested[name].__name__}.")
        if self.kind == "huf" and self.salaries:
            raise AikarException("An HUF cannot have salary income.")
        if self.kind == "huf" and any(b.kind == "44ADA" for b in self.businesses):
            raise AikarException("An HUF cannot use section 44ADA.")

    def age_in(self, year: str) -> int:
        """Age that decides the slab. Someone born on 1 April turns a year older on 31 March."""
        if self.kind == "huf":
            return 0
        if self.date_of_birth is None:
            return self.age
        born = self.date_of_birth
        year_after = int(year[:4]) + 1
        if born > date(year_after, 3, 31):
            raise AikarException("Taxpayer.date_of_birth is after the end of the year.")
        return year_after - born.year - (0 if (born.month, born.day) <= (4, 1) else 1)
