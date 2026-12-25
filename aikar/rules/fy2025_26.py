from datetime import date
from decimal import Decimal

from aikar.rules.base import (FOUR_METROS, NEW_REGIME_SURCHARGE, OLD_REGIME, RegimeRules,
                              YearRules, slabs)

NEW_REGIME = RegimeRules(
    slabs=slabs((400000, "0"), (800000, "0.05"), (1200000, "0.10"), (1600000, "0.15"),
                (2000000, "0.20"), (2400000, "0.25"), (None, "0.30")),
    standard_deduction=75000,
    family_pension_cap=25000,
    rebate_income_limit=1200000,
    rebate_max=60000,
    rebate_marginal_relief=True,
    surcharge=NEW_REGIME_SURCHARGE,
    employer_nps_rate=Decimal("0.14"),
    government_nps_rate=Decimal("0.14"),
)

RULES = YearRules(
    year="2025-26",
    act="1961",
    new=NEW_REGIME,
    old=OLD_REGIME,
    hra_metros=FOUR_METROS,
    dividend_interest_rate=Decimal("0.20"),
    due_date=date(2026, 7, 31),
    due_date_business=date(2026, 8, 31),
    due_date_audit=date(2026, 11, 21),  # extended by CBDT on 28 September 2026
    last_date_belated=date(2026, 12, 31),
)
