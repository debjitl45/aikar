"""Who can use the simple returns, ITR-1 and ITR-4. The new regime's rebate depends on this too."""
from __future__ import annotations

from typing import List

from aikar.models import ZERO, Taxpayer

INCOME_LIMIT = 5000000
SHARE_GAIN_LIMIT = 125000


def why_not_simple(person: Taxpayer, total_income, special_income, gains, losses_left) -> List[str]:
    """Reasons that rule out ITR-1 and ITR-4, from the figures in a TaxResult."""
    sections = {item.section: item.amount for item in special_income}
    gains_112a = sections.pop("112A", ZERO)
    reasons = []
    if any(not b.presumptive for b in person.businesses):
        reasons.append("business income that is not presumptive (44AD or 44ADA)")
    if not person.resident:
        reasons.append("not a resident")
    if total_income - gains_112a > INCOME_LIMIT:
        reasons.append("total income is over ₹50 lakh")
    if len(person.houses) > 2:
        reasons.append("more than two house properties")
    if any(gain.rule.section != "112A" for gain in gains):
        reasons.append("capital gains other than long-term gains on listed shares and equity funds")
    elif gains_112a > SHARE_GAIN_LIMIT:
        reasons.append("long-term gains on shares are over ₹1.25 lakh")
    if "115BB" in sections:
        reasons.append("lottery or gaming winnings")
    if person.other.agricultural > 5000:
        reasons.append("agricultural income is over ₹5,000")
    if person.losses or losses_left:
        reasons.append("losses brought forward or to carry forward")
    if person.director:
        reasons.append("director in a company")
    if person.unlisted_shares:
        reasons.append("held unlisted shares")
    if person.foreign_assets or person.foreign:
        reasons.append("foreign income or assets")
    return reasons
