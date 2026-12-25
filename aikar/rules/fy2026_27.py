from datetime import date
from decimal import Decimal

from aikar.rules.base import FOUR_METROS, OLD_REGIME, YearRules
from aikar.rules.fy2025_26 import NEW_REGIME

# First year of the Income-tax Act, 2025. Slabs are the same as for 2025-26.
RULES = YearRules(
    year="2026-27",
    act="2025",
    new=NEW_REGIME,
    old=OLD_REGIME,
    hra_metros=FOUR_METROS + ("bengaluru", "bangalore", "hyderabad", "pune", "ahmedabad"),
    dividend_interest_rate=Decimal("0"),
    due_date=date(2027, 7, 31),
    due_date_business=date(2027, 8, 31),
    due_date_audit=date(2027, 10, 31),
    last_date_belated=date(2027, 12, 31),
    # 15,000 a month until 16 September 2026, then 25,000
    pf_wage_ceiling=5 * 15000 + Decimal(15000 * 16 + 25000 * 14) / 30 + 6 * 25000,
)
