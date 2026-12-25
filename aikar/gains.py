"""Capital gains worked out from purchase and sale prices."""
from __future__ import annotations

from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import List, Optional

from aikar._validation import round_rupee, to_date
from aikar.assets import GainRule, add_months, gain_rule, normalise_asset
from aikar.exceptions import AikarException
from aikar.models import ZERO, Sale, _choice, _Input
from aikar.rules import financial_year, inflation_index

GRANDFATHERED_BEFORE = date(2018, 2, 1)
BUYBACK_DIVIDEND_FROM = date(2024, 10, 1)
BUYBACK_DIVIDEND_UNTIL = date(2026, 4, 1)
NEW_HOUSE_CAP = 100000000
BOND_CAP = 5000000
TRADED_ON_EXCHANGE = ("equity", "gold etf", "sgb", "listed bonds")


@dataclass
class SaleGain:
    """
    The gain or loss on one sale.

    gain: after any reinvestment exemption; negative for a loss.
    indexed_gain: for property where 20% on the indexed gain can be chosen; otherwise None.
    dividend: buyback money that is taxed as a dividend instead.
    """
    sale: Sale
    rule: GainRule
    cost: Decimal
    gain: Decimal
    exemption: Decimal = ZERO
    indexed_gain: Optional[Decimal] = None
    dividend: Decimal = ZERO
    notes: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "name": self.sale.name, "asset": self.sale.asset,
            "bought_on": self.sale.bought_on.isoformat(), "sold_on": self.sale.sold_on.isoformat(),
            "long_term": self.rule.long_term, "section": self.rule.section,
            "rate": None if self.rule.rate is None else float(self.rule.rate),
            "cost_used": round_rupee(self.cost), "exemption": round_rupee(self.exemption),
            "gain": round_rupee(self.gain),
            "indexed_gain": None if self.indexed_gain is None else round_rupee(self.indexed_gain),
            "notes": list(self.notes),
        }


def _indexed_cost(sale: Sale) -> Decimal:
    sold = inflation_index(sale.sold_on)
    total = sale.cost * sold / inflation_index(sale.bought_on)
    for on, amount in sale.improvements:
        total += amount * sold / inflation_index(on)
    return total


def _reinvestment_exemption(sale: Sale, rule: GainRule, gain: Decimal) -> Decimal:
    if not sale.reinvested or gain <= 0:
        return ZERO
    if not rule.long_term or rule.section not in ("112", "112A"):
        raise AikarException("Sections 54, 54F and 54EC are only for long-term gains.")
    exempt = ZERO
    for item in sale.reinvested:
        if item.section in ("54", "54EC") and sale.asset != "real estate":
            raise AikarException(f"Section {item.section} is only for the sale of property.")
        if item.section == "54EC":
            earliest, latest, cap = sale.sold_on, add_months(sale.sold_on, 6), BOND_CAP
        else:
            earliest, latest = add_months(sale.sold_on, -12), add_months(sale.sold_on, 36)
            cap = NEW_HOUSE_CAP
        if item.on is not None and not earliest <= item.on <= latest:
            raise AikarException(
                f"For section {item.section}, the money must be reinvested between {earliest} "
                f"and {latest}.")
        amount = min(item.amount, Decimal(cap))
        if item.section == "54F":
            net_proceeds = sale.proceeds - sale.expenses
            exempt += gain * min(amount / net_proceeds, 1) if net_proceeds > 0 else ZERO
        else:
            exempt += amount
    return min(exempt, gain)


def sale_gain(sale: Sale, indexation_choice: bool = True) -> SaleGain:
    """
    The gain on one sale. indexation_choice: False for non-residents, who cannot choose 20% on the
    indexed gain for property.
    """
    rule = gain_rule(sale.asset, sale.bought_on, sale.sold_on, sale.stt_paid)
    net_proceeds = sale.proceeds - sale.expenses
    cost = sale.cost + sum((amount for _, amount in sale.improvements), ZERO)
    notes = []

    if sale.buyback and sale.sold_on < BUYBACK_DIVIDEND_UNTIL:
        if sale.sold_on < BUYBACK_DIVIDEND_FROM:
            return SaleGain(sale, rule, cost, ZERO, notes=[
                "Exempt: before 1 October 2024 the company paid the tax on a buyback."])
        return SaleGain(sale, rule, cost, -cost, dividend=sale.proceeds, notes=[
            "Buyback: the money received is a dividend and the cost is a capital loss."])
    if sale.buyback:
        notes.append("Promoters pay extra tax on a buyback, which is not included.")

    if sale.sgb_redemption:
        # From 1 April 2026 only the first buyer who holds to maturity is exempt
        if sale.sold_on < BUYBACK_DIVIDEND_UNTIL or (
                sale.sgb_redemption == "maturity" and sale.original_subscriber):
            return SaleGain(sale, rule, cost, ZERO, notes=["Exempt: gold bond redeemed by the RBI."])

    if rule.section == "115BBH":
        # Only the purchase cost can be deducted
        cost, net_proceeds = sale.cost, sale.proceeds
        return SaleGain(sale, rule, cost, net_proceeds - cost)

    if rule.section == "112A" and sale.bought_on < GRANDFATHERED_BEFORE:
        if sale.fair_value_2018 is None:
            notes.append("Bought before 1 February 2018: give fair_value_2018 to use the value on "
                         "31 January 2018 as the cost, which can lower the gain.")
        else:
            cost = max(cost, min(sale.fair_value_2018, sale.proceeds))

    indexed_gain = None
    if rule.indexation == "required":
        cost = _indexed_cost(sale)
    elif rule.indexation == "optional" and indexation_choice:
        indexed_gain = net_proceeds - _indexed_cost(sale)

    gain = net_proceeds - cost
    exemption = _reinvestment_exemption(sale, rule, gain)
    if exemption and any(item.section == "54F" for item in sale.reinvested):
        notes.append("Section 54F is only for someone who owns at most one other house.")
    if indexed_gain is not None:
        # The law lets indexation reduce a gain, but not create a loss
        indexed_gain = max(ZERO, indexed_gain)
        indexed_gain -= _reinvestment_exemption(sale, rule, indexed_gain)
    return SaleGain(sale, rule, cost, gain - exemption, exemption, indexed_gain, notes=notes)


@dataclass
class Trade(_Input):
    """
    One line of a trade book.

    side: 'buy', 'sell', 'bonus' (free shares; amount is ignored) or 'split' (quantity is the
        number of shares each old share became, e.g. 5 for a 1:5 split).
    amount: total value. charges: brokerage and other costs, but not STT.
    fair_value_2018: value per unit on 31 January 2018, for shares and equity funds bought before.
    """
    name: str
    side: str
    on: date
    quantity: Decimal
    amount: Decimal = ZERO
    asset: str = "equity"
    charges: Decimal = ZERO
    fair_value_2018: Optional[Decimal] = None

    _money = ("quantity", "amount", "charges", "fair_value_2018")

    def __post_init__(self):
        self._clean_money()
        self.on = to_date("Trade.on", self.on)
        self.asset = normalise_asset(self.asset)
        _choice("Trade.side", self.side, ("buy", "sell", "bonus", "split"))
        if self.quantity <= 0:
            raise AikarException("Trade.quantity must be more than 0.")


@dataclass
class Holding:
    """Units still held after matching. cost is their total cost."""
    name: str
    asset: str
    bought_on: date
    quantity: Decimal
    cost: Decimal
    fair_value_2018: Optional[Decimal] = None  # per unit


@dataclass
class Matched:
    """
    sales: one Sale for each lot sold, oldest first.
    intraday_profit: profit or loss on shares bought and sold on the same day, by financial year.
        It is speculative business income, not a capital gain.
    holdings: lots not sold yet.
    """
    sales: List[Sale]
    intraday_profit: dict
    holdings: List[Holding]

    def sales_in(self, year: str) -> List[Sale]:
        return [sale for sale in self.sales if financial_year(sale.sold_on) == year]


def _take(trades, quantity):
    """Take a quantity from the front of a list of trades. Returns its value and what is left."""
    value, left = ZERO, []
    for trade in trades:
        used = min(quantity, trade.quantity)
        quantity -= used
        charge_sign = 1 if trade.side == "buy" else -1
        value += (trade.amount + charge_sign * trade.charges) * used / trade.quantity
        rest = trade.quantity - used
        if rest:
            left.append(Trade(trade.name, trade.side, trade.on, rest,
                              trade.amount * rest / trade.quantity, trade.asset,
                              trade.charges * rest / trade.quantity, trade.fair_value_2018))
    return value, left


def _match_same_day(buys, sells):
    """Take shares bought and sold on the same day out of both lists. Returns the profit too."""
    matched = min(sum((t.quantity for t in buys), ZERO), sum((t.quantity for t in sells), ZERO))
    cost, buys = _take(buys, matched)
    value, sells = _take(sells, matched)
    return value - cost, buys, sells


def match_fifo(trades: List[Trade]) -> Matched:
    """
    Match sales with purchases, oldest first, as the tax rules ask for shares and fund units.

    Shares bought and sold on the same day are taken out first as intraday trades. Pass every
    purchase, including those from earlier years. Raises if more is sold than was bought.
    Keep separate demat accounts and fund folios apart by giving them different names.
    """
    by_name = defaultdict(list)
    for trade in trades:
        by_name[trade.name, trade.asset].append(trade)

    sales, holdings, intraday_profit = [], [], {}
    for (name, asset), group in by_name.items():
        days = defaultdict(list)
        for trade in group:
            days[trade.on].append(trade)
        lots = deque()
        for on in sorted(days):
            today = days[on]
            for trade in today:
                if trade.side == "split":
                    for lot in lots:
                        lot.quantity *= trade.quantity
                        if lot.fair_value_2018 is not None:
                            lot.fair_value_2018 /= trade.quantity
            buys = [t for t in today if t.side == "buy"]
            sells = [t for t in today if t.side == "sell"]
            if asset in TRADED_ON_EXCHANGE and buys and sells:
                profit, buys, sells = _match_same_day(buys, sells)
                year = financial_year(on)
                intraday_profit[year] = intraday_profit.get(year, ZERO) + profit
            for trade in buys + [t for t in today if t.side == "bonus"]:
                cost = ZERO if trade.side == "bonus" else trade.amount + trade.charges
                lots.append(Holding(name, asset, on, trade.quantity, cost, trade.fair_value_2018))
            for trade in sells:
                sales.extend(_sell(trade, lots))
        holdings.extend(lots)
    sales.sort(key=lambda sale: (sale.sold_on, sale.name, sale.bought_on))
    return Matched(sales, intraday_profit, holdings)


def _plain(quantity) -> str:
    text = f"{quantity:f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _sell(trade: Trade, lots) -> List[Sale]:
    held = sum((lot.quantity for lot in lots), ZERO)
    if trade.quantity > held:
        raise AikarException(
            f"{trade.name}: {_plain(trade.quantity)} sold on {trade.on} but only "
            f"{_plain(held)} held. "
            "Add the earlier purchases, bonus shares or splits.")
    sales, left = [], trade.quantity
    while left > 0:
        lot = lots[0]
        used = min(left, lot.quantity)
        cost = lot.cost * used / lot.quantity
        sales.append(Sale(
            asset=lot.asset, bought_on=lot.bought_on, sold_on=trade.on, cost=cost,
            proceeds=trade.amount * used / trade.quantity,
            expenses=trade.charges * used / trade.quantity, name=lot.name, quantity=used,
            fair_value_2018=None if lot.fair_value_2018 is None else lot.fair_value_2018 * used))
        lot.quantity -= used
        lot.cost -= cost
        left -= used
        if not lot.quantity:
            lots.popleft()
    return sales
