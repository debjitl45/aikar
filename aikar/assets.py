"""How a sale of each kind of asset is taxed. The rules turn on the dates of purchase and sale."""
from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from aikar.exceptions import AikarException

EQUITY = ("equity", "equity mutual fund")
DEBT = ("debt", "debt fund")
LISTED = EQUITY + ("listed bonds", "sgb", "gold etf")
ASSET_TYPES = EQUITY + DEBT + (
    "gold", "gold etf", "real estate", "unlisted shares", "foreign shares", "listed bonds",
    "unlisted bonds", "sgb", "other fund", "crypto")

FIRST_SUPPORTED_SALE = date(2018, 4, 1)  # equity long-term gains became taxable
RATES_CHANGED = date(2024, 7, 23)  # Finance (No. 2) Act, 2024
EQUITY_EXEMPTION_RAISED = date(2024, 4, 1)
CRYPTO_TAX_STARTED = date(2022, 4, 1)
# Section 50AA: units bought from this date are taxed at slab rates however long they are held
SECTION_50AA_STARTED = date(2023, 4, 1)
SECTION_50AA_NARROWED = date(2025, 4, 1)  # from here it covers only funds that hold mostly debt


@dataclass(frozen=True)
class GainRule:
    long_term: bool
    section: str  # '111A', '112', '112A', '115BBH' or 'slab'
    rate: Optional[Decimal]  # None means the gain is added to income and taxed at slab rates
    exempt_limit: int = 0  # yearly exemption shared by all section 112A gains
    indexation: Optional[str] = None  # 'required', 'optional' or None


def add_months(start: date, months: int) -> date:
    years, month_index = divmod(start.month - 1 + months, 12)
    year, month = start.year + years, month_index + 1
    return date(year, month, min(start.day, calendar.monthrange(year, month)[1]))


def normalise_asset(asset: str) -> str:
    name = asset.strip().lower() if isinstance(asset, str) else asset
    if name not in ASSET_TYPES:
        choices = ", ".join(f"'{choice}'" for choice in ASSET_TYPES)
        raise AikarException(f"Invalid asset type. Please choose from {choices}.")
    return name


def _long_term_months(asset: str, sold_on: date) -> int:
    if asset in LISTED and not (asset == "gold etf" and sold_on < RATES_CHANGED):
        return 12
    if asset in ("real estate", "unlisted shares", "foreign shares") or sold_on >= RATES_CHANGED:
        return 24
    return 36


def _always_slab_rate(asset: str, bought_on: date, sold_on: date) -> bool:
    if asset == "unlisted bonds":
        return sold_on >= RATES_CHANGED
    if bought_on < SECTION_50AA_STARTED:
        return False
    return asset in DEBT or (
        asset in ("gold etf", "other fund") and sold_on < SECTION_50AA_NARROWED)


def gain_rule(asset: str, bought_on: date, sold_on: date, stt_paid: bool = True) -> GainRule:
    """The tax treatment of one sale. Raises for sales before 1 April 2018."""
    if sold_on < FIRST_SUPPORTED_SALE:
        raise AikarException("Sales before 1 April 2018 are not supported.")
    old_rates = sold_on < RATES_CHANGED
    long_term = sold_on > add_months(bought_on, _long_term_months(asset, sold_on))

    if asset == "crypto":
        if sold_on < CRYPTO_TAX_STARTED:
            raise AikarException("Crypto sales before 1 April 2022 are not supported.")
        return GainRule(long_term, "115BBH", Decimal("0.30"))

    if asset in EQUITY and stt_paid:
        if long_term:
            limit = 100000 if sold_on < EQUITY_EXEMPTION_RAISED else 125000
            return GainRule(True, "112A", Decimal("0.10" if old_rates else "0.125"), limit)
        return GainRule(False, "111A", Decimal("0.15" if old_rates else "0.20"))

    if not long_term or _always_slab_rate(asset, bought_on, sold_on):
        return GainRule(False, "slab", None)

    if not old_rates:
        optional = asset == "real estate" and bought_on < RATES_CHANGED
        return GainRule(True, "112", Decimal("0.125"), indexation="optional" if optional else None)
    if asset in LISTED and asset != "gold etf":
        return GainRule(True, "112", Decimal("0.10"))
    return GainRule(True, "112", Decimal("0.20"),
                    indexation=None if asset == "unlisted bonds" else "required")
