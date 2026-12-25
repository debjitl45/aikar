"""Read trades and tax credits from files you already have."""
from __future__ import annotations

import csv
import io
import json
import re
import warnings
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional

from aikar._validation import to_date, to_money
from aikar.assets import normalise_asset
from aikar.exceptions import AikarException
from aikar.gains import Trade
from aikar.models import ZERO

# Column names used by brokers, in lower case with spaces for underscores
COLUMNS = {
    "name": ("symbol", "tradingsymbol", "trading symbol", "scrip", "scrip name", "stock",
             "stock name", "stock symbol", "security name", "scheme name", "instrument", "name"),
    "side": ("trade type", "side", "type", "buy/sell", "transaction type", "action"),
    "on": ("trade date", "date", "transaction date", "execution date",
           "execution date and time", "order date"),
    "quantity": ("quantity", "qty", "units", "shares"),
    "price": ("price", "trade price", "average price", "avg price", "rate", "nav"),
    "amount": ("amount", "value", "trade value", "total amount"),
    "charges": ("charges", "brokerage", "total charges"),
    "asset": ("asset", "asset type"),
}
SIDES = {"buy": "buy", "b": "buy", "purchase": "buy", "sell": "sell", "s": "sell",
         "redemption": "sell", "redeem": "sell", "bonus": "bonus", "split": "split"}


STATUS_COLUMNS = ("status", "order status")
NOT_TRADED = ("rejected", "cancelled", "canceled", "failed", "pending", "expired")


def _read_text(source) -> str:
    """source is a path, or an open text file."""
    if hasattr(source, "read"):
        return source.read()
    data = Path(source).read_bytes()
    if data.startswith(b"PK"):
        raise AikarException(f"{source} is an Excel or zip file. Save the sheet as CSV first.")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")  # Excel on Windows


def _find_columns(header: List[str]) -> Dict[str, int]:
    names = [cell.strip().lower().replace("_", " ") for cell in header]
    return {field: names.index(alias) for field, aliases in COLUMNS.items()
            for alias in reversed(aliases) if alias in names}


def read_trades(source, asset: str = "equity",
                assets: Optional[Dict[str, str]] = None) -> List[Trade]:
    """
    Trades from a broker's CSV, such as a Zerodha tradebook, ready for match_fifo().

    Finds columns by name: a symbol, buy or sell, date, quantity, and price or amount; charges and
    asset are optional. asset is used for every row without its own asset column. assets sets it by
    symbol, e.g. {'GOLDBEES': 'gold etf'}. Dates like 03/04/2025 are read as 3 April.
    Futures and options rows are skipped with a warning: they are business income.

    If the file has ISINs, gold bonds and gold or silver ETFs are recognised when asset is
    'equity'. A warning lists anything else that is not an ordinary share, such as other ETFs.
    """
    rows = list(csv.reader(io.StringIO(_read_text(source))))
    for start, row in enumerate(rows):  # noqa: B007 (used after the loop)
        columns = _find_columns(row)
        if {"name", "side", "on", "quantity"} <= set(columns) and (
                "price" in columns or "amount" in columns):
            break
    else:
        raise AikarException("No header row found. The file needs columns for symbol, buy or sell, "
                             "date, quantity, and price or amount.")
    header = [cell.strip().lower() for cell in rows[start]]
    segment = header.index("segment") if "segment" in header else None
    status = next((i for i, cell in enumerate(header) if cell in STATUS_COLUMNS), None)
    isin = header.index("isin") if "isin" in header else None

    trades, skipped, unusual = [], 0, set()
    for number, row in enumerate(rows[start + 1:], start + 2):
        if not any(row):
            continue
        cells = {field: row[i].strip() if i < len(row) else "" for field, i in columns.items()}
        if segment is not None and row[segment].strip().upper() not in ("EQ", "MF", ""):
            skipped += 1
            continue
        if status is not None and row[status].strip().lower() in NOT_TRADED:
            continue
        side = SIDES.get(cells["side"].lower())
        if side is None:
            raise AikarException(f"Row {number}: '{cells['side']}' is not buy, sell, bonus or split.")
        # Some brokers write times after the date
        on = to_date(f"Row {number} date", re.split(r"[T ]", cells["on"])[0])
        quantity = to_money(f"Row {number} quantity", cells["quantity"])
        if cells.get("amount"):
            amount = to_money(f"Row {number} amount", cells["amount"])
        else:
            amount = quantity * to_money(f"Row {number} price", cells.get("price") or "0")
        name = cells["name"]
        row_asset = (assets or {}).get(name) or cells.get("asset")
        if not row_asset:
            row_asset = asset
            if isin is not None and normalise_asset(asset) == "equity":
                row_asset = _asset_from_isin(name, row[isin].strip().upper())
                if row_asset is None:
                    row_asset = asset
                    unusual.add(name)
        trades.append(Trade(
            name=name, side=side, on=on, quantity=quantity, amount=amount,
            asset=row_asset,
            charges=to_money(f"Row {number} charges", cells.get("charges") or "0")))
    if skipped:
        warnings.warn(f"Skipped {skipped} rows that are not in the equity segment. Enter profit "
                      "from futures and options as Business income.", stacklevel=2)
    if unusual:
        warnings.warn(f"Taken as shares, but the ISIN says they are something else: "
                      f"{', '.join(sorted(unusual))}. This is right for ETFs of Indian shares. For "
                      "others, set the type, e.g. assets={'LIQUIDBEES': 'debt fund'}.",
                      stacklevel=2)
    return trades


def _asset_from_isin(name: str, isin: str) -> Optional[str]:
    """None if it is not an ordinary share and the kind cannot be told."""
    if len(isin) != 12:
        return "sgb" if re.match(r"SGB[A-Z]{3}\d\d", name.upper()) else "equity"
    if isin.startswith("IN00") and name.upper().startswith("SGB"):
        return "sgb"
    if isin.startswith("INF") and re.search("GOLD|SILVER", name.upper()):
        return "gold etf"
    # Characters 8 and 9 of a company's ISIN are 01 for ordinary shares
    return "equity" if isin.startswith(("INE", "IN9")) and isin[7:9] == "01" else None


CAS_BUYS = ("PURCHASE", "PURCHASE_SIP", "DIVIDEND_REINVEST", "SWITCH_IN")
CAS_SELLS = ("REDEMPTION", "SWITCH_OUT")
CAS_NO_UNITS = ("STT_TAX", "STAMP_DUTY_TAX", "TDS_TAX", "DIVIDEND_PAYOUT")
CAS_ASSETS = {"EQUITY": "equity mutual fund", "DEBT": "debt fund"}


def trades_from_cas(statement, assets: Optional[Dict[str, str]] = None,
                    values_2018: Optional[dict] = None) -> List[Trade]:
    """
    Mutual fund trades from a CAMS/KFintech statement read by casparser, ready for match_fifo().

    statement: the JSON that casparser writes, as a path or as a dict. It must be a detailed
        statement that starts before your first purchase.
    assets: asset type by ISIN, for funds casparser did not mark as equity or debt.
    values_2018: NAV on 31 January 2018 by ISIN, for equity funds bought before that.
    """
    if not isinstance(statement, dict):
        statement = json.loads(_read_text(statement))
    if not isinstance(statement, dict) or "folios" not in statement:
        raise AikarException("This is not a CAMS or KFintech statement read by casparser. NSDL and "
                             "CDSL statements do not list what you paid, so they cannot be used.")
    if statement.get("cas_type") == "SUMMARY":
        raise AikarException("This is a summary statement, which has no transactions. Ask CAMS or "
                             "KFintech for a detailed one.")
    trades = []
    for folio in statement["folios"]:
        for scheme in folio["schemes"]:
            isin = scheme.get("isin")
            name = f"{scheme['scheme']} ({folio['folio']})"
            asset = (assets or {}).get(isin) or CAS_ASSETS.get(scheme.get("type"))
            if asset is None:
                asset = "other fund"
                warnings.warn(f"{name}: the kind of fund is not known, so it is taken as neither "
                              f"equity nor debt. Pass assets={{'{isin}': ...}} to set it.",
                              stacklevel=2)
            if to_money("Opening balance", scheme.get("open") or 0):
                raise AikarException(f"{name}: the statement starts after the first purchase. "
                                     "Get one that covers the whole period.")
            trades += _scheme_trades(name, asset, scheme["transactions"],
                                     (values_2018 or {}).get(isin))
    return trades


def _scheme_trades(name, asset, transactions, value_2018) -> List[Trade]:
    stamp_duty = defaultdict(lambda: ZERO)
    for item in transactions:
        if item["type"] == "STAMP_DUTY_TAX":
            stamp_duty[item["date"]] += abs(_signed(item["amount"]))
    trades = []
    for item in transactions:
        kind, units = item["type"], abs(_signed(item.get("units")))
        if kind in CAS_NO_UNITS or not units:
            continue
        if kind not in CAS_BUYS + CAS_SELLS + ("BONUS",):
            warnings.warn(f"{name}: skipped '{item['description']}' on {item['date']} "
                          f"({kind}). Add it yourself if it changed your units.", stacklevel=4)
            continue
        side = "bonus" if kind == "BONUS" else "buy" if kind in CAS_BUYS else "sell"
        # Stamp duty is part of the cost, and is printed on a line of its own
        charges = stamp_duty.pop(item["date"], ZERO) if side == "buy" else ZERO
        trades.append(Trade(name=name, side=side, on=item["date"], quantity=units,
                            amount=abs(_signed(item.get("amount"))), asset=asset, charges=charges,
                            fair_value_2018=value_2018 if side == "buy" else None))
    return trades


def _signed(value):
    return to_money("Amount", value or 0, allow_negative=True)


TAN = re.compile(r"[A-Z]{4}[0-9]{5}[A-Z]")
SECTION = re.compile(r"(?:19[2-6]|206)[A-Z]{0,4}")


def read_26as(source) -> List[dict]:
    """
    Tax deducted or collected, from the text version of Form 26AS.

    Experimental: written from the published layout and not yet tried on a real file, so compare the
    result with the PDF. Tax on property sales or rent, where the buyer has no TAN, is not read.

    Returns one entry for each deductor: name, tan, sections, income, tax and kind ('tds' or 'tcs').
    Unzip the file first; the password is your date of birth as ddmmyyyy.
    """
    entries: List[dict] = []
    kind = None
    for line in _read_text(source).splitlines():
        cells = [cell.strip() for cell in line.split("^")]
        text = line.lower()
        if "name of deductor" in text:
            kind = "tds"
        elif "name of collector" in text:
            kind = "tcs"
        elif text.lstrip("^ ").startswith("part"):
            kind = None
        elif kind:
            tan_at = next((i for i, cell in enumerate(cells) if TAN.fullmatch(cell)), None)
            if tan_at:
                numbers = [cell for cell in cells[tan_at + 1:] if cell]
                if len(numbers) < 3:
                    raise AikarException(f"Could not read this Form 26AS line: {line}")
                entries.append({
                    "name": cells[tan_at - 1], "tan": cells[tan_at], "sections": [],
                    "income": _signed(numbers[-3]), "tax": _signed(numbers[-2]), "kind": kind})
            elif entries:
                section = next((cell for cell in cells if SECTION.fullmatch(cell)), None)
                if section and section not in entries[-1]["sections"]:
                    entries[-1]["sections"].append(section)
    if not entries:
        raise AikarException("No tax credits found. Use the text (.txt) version of Form 26AS, "
                             "whose columns are separated by '^'.")
    return entries
