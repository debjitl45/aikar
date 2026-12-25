from datetime import date
from decimal import Decimal

from aikar.rules.base import (FOUR_METROS, NEW_REGIME_SURCHARGE, OLD_REGIME, RegimeRules,
                              YearRules, slabs)

RULES = YearRules(
    year="2024-25",
    act="1961",
    new=RegimeRules(
        slabs=slabs((300000, "0"), (700000, "0.05"), (1000000, "0.10"), (1200000, "0.15"),
                    (1500000, "0.20"), (None, "0.30")),
        standard_deduction=75000,
        family_pension_cap=25000,
        rebate_income_limit=700000,
        rebate_max=25000,
        rebate_marginal_relief=True,
        surcharge=NEW_REGIME_SURCHARGE,
        employer_nps_rate=Decimal("0.14"),
        government_nps_rate=Decimal("0.14"),
    ),
    old=OLD_REGIME,
    hra_metros=FOUR_METROS,
    dividend_interest_rate=Decimal("0.20"),
    due_date=date(2025, 9, 16),  # extended from 31 July
    due_date_business=date(2025, 9, 16),
    due_date_audit=date(2025, 12, 10),
    last_date_belated=date(2025, 12, 31),
)
