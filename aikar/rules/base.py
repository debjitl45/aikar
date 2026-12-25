from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional, Tuple

# (upper limit of the slab or None for the last one, rate)
Slabs = Tuple[Tuple[Optional[int], Decimal], ...]


def slabs(*bands) -> Slabs:
    return tuple((limit, Decimal(rate)) for limit, rate in bands)


@dataclass(frozen=True)
class RegimeRules:
    slabs: Slabs
    standard_deduction: int
    family_pension_cap: int
    rebate_income_limit: int
    rebate_max: int
    rebate_marginal_relief: bool
    surcharge: Tuple[Tuple[int, Decimal], ...]  # (total income above which it applies, rate)
    employer_nps_rate: Decimal
    government_nps_rate: Decimal
    senior_slabs: Optional[Slabs] = None  # age 60 to 79
    super_senior_slabs: Optional[Slabs] = None  # age 80 and over

    def slabs_for_age(self, age: int) -> Slabs:
        if age >= 80 and self.super_senior_slabs:
            return self.super_senior_slabs
        if age >= 60 and self.senior_slabs:
            return self.senior_slabs
        return self.slabs


@dataclass(frozen=True)
class YearRules:
    """Everything that changes from one financial year to the next."""
    year: str  # financial year, e.g. '2025-26'
    act: str  # '1961' or '2025'
    new: RegimeRules
    old: RegimeRules
    hra_metros: Tuple[str, ...]
    dividend_interest_rate: Decimal  # share of dividends that interest paid can reduce
    due_date: date  # individuals with no business income
    due_date_business: date  # business income, no audit
    due_date_audit: date
    last_date_belated: date
    pf_wage_ceiling: Decimal = Decimal(12 * 15000)  # provident fund ceiling, whole year
    cess: Decimal = Decimal("0.04")

    @property
    def start(self) -> date:
        return date(int(self.year[:4]), 4, 1)

    @property
    def end(self) -> date:
        return date(int(self.year[:4]) + 1, 3, 31)

    @property
    def assessment_year(self) -> str:
        first = int(self.year[:4]) + 1
        return f"{first}-{(first + 1) % 100:02d}"

    def regime(self, name: str) -> RegimeRules:
        return self.new if name == "new" else self.old


OLD_REGIME = RegimeRules(
    slabs=slabs((250000, "0"), (500000, "0.05"), (1000000, "0.20"), (None, "0.30")),
    senior_slabs=slabs((300000, "0"), (500000, "0.05"), (1000000, "0.20"), (None, "0.30")),
    super_senior_slabs=slabs((500000, "0"), (1000000, "0.20"), (None, "0.30")),
    standard_deduction=50000,
    family_pension_cap=15000,
    rebate_income_limit=500000,
    rebate_max=12500,
    rebate_marginal_relief=False,
    surcharge=((5000000, Decimal("0.10")), (10000000, Decimal("0.15")),
               (20000000, Decimal("0.25")), (50000000, Decimal("0.37"))),
    employer_nps_rate=Decimal("0.10"),
    government_nps_rate=Decimal("0.14"),
)

NEW_REGIME_SURCHARGE = OLD_REGIME.surcharge[:3]

FOUR_METROS = ("delhi", "new delhi", "mumbai", "kolkata", "chennai")
