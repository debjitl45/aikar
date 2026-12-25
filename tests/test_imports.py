import io
import json

import pytest

from aikar import AikarException, match_fifo, read_26as, read_trades, trades_from_cas

ZERODHA = """symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id
INFY,INE009A01021,2023-04-03,NSE,EQ,EQ,buy,false,10.000000,1400.000000,1
INFY,INE009A01021,2025-06-10,NSE,EQ,EQ,sell,false,4.000000,1600.000000,2
"""


def test_tradebook():
    sale, = match_fifo(read_trades(io.StringIO(ZERODHA))).sales
    assert (sale.name, sale.quantity, sale.cost, sale.proceeds) == ("INFY", 4, 5600, 6400)


def test_yearly_files_with_title_rows(tmp_path):
    paths = [tmp_path / "2023.csv", tmp_path / "2025.csv"]
    header, buy, sell = ZERODHA.splitlines(True)
    for path, row in zip(paths, (buy, sell)):
        path.write_text(f"Client ID,AB1234\n\nTradebook for Equity\n\n{header}{row}", encoding="utf-8")
    assert match_fifo(read_trades(paths[0]) + read_trades(paths[1])).sales[0].cost == 5600


def test_gold_bonds_and_funds_are_not_taken_as_shares():
    rows = ZERODHA + "".join(
        f"{symbol},{isin},2025-06-10,NSE,EQ,EQ,buy,false,1,10,3\n" for symbol, isin in (
            ("GOLDBEES", "INF204KB17I5"), ("SGBAUG28V", "IN0020200187"),
            ("LIQUIDBEES", "INF732E01037"), ("EMBASSY", "INE041025011")))
    with pytest.warns(UserWarning, match="something else: EMBASSY, LIQUIDBEES"):
        assets = {trade.name: trade.asset for trade in read_trades(io.StringIO(rows))}
    assert assets == {"INFY": "equity", "GOLDBEES": "gold etf", "SGBAUG28V": "sgb",
                      "LIQUIDBEES": "equity", "EMBASSY": "equity"}
    given = read_trades(io.StringIO(rows), assets={"LIQUIDBEES": "debt fund", "EMBASSY": "equity"})
    assert [t.asset for t in given if t.name == "LIQUIDBEES"] == ["debt fund"]


def test_times_and_order_status():
    trades = read_trades(io.StringIO(
        "Stock name,Symbol,ISIN,Type,Quantity,Value,Execution date and time,Order status\n"
        "INFOSYS LTD,INFY,INE009A01021,BUY,10,14205,03-04-2023 09:32 AM,Executed\n"
        "INFOSYS LTD,INFY,INE009A01021,BUY,10,14205,,Rejected\n"))
    assert [(t.name, t.amount, t.on.day) for t in trades] == [("INFY", 14205, 3)]


def test_excel_file_is_explained(tmp_path):
    path = tmp_path / "trades.xlsx"
    path.write_bytes(b"PK\x03\x04rest")
    with pytest.raises(AikarException, match="Save the sheet as CSV"):
        read_trades(path)


def test_other_column_names_and_title_rows(tmp_path):
    path = tmp_path / "trades.csv"
    path.write_text("Trades of A Person\n\nScrip Name,Buy/Sell,Trade Date,Qty,Value,Brokerage\n"
                    'GOLDBEES,B,03-04-2023,"1,000","50,000",20\n', encoding="utf-8")
    trade, = read_trades(path, assets={"GOLDBEES": "gold etf"})
    assert (trade.asset, trade.quantity, trade.amount, trade.charges) == ("gold etf", 1000, 50000, 20)
    assert trade.on.isoformat() == "2023-04-03"


def test_excel_file_from_windows(tmp_path):
    path = tmp_path / "trades.csv"
    path.write_bytes("symbol,side,date,qty,price\nCAF\u00c9,buy,2025-01-01,1,1\n".encode("cp1252"))
    assert read_trades(path)[0].name == "CAF\u00c9"


def test_derivatives_are_skipped_with_a_warning():
    rows = ZERODHA + "NIFTY,,2025-06-10,NSE,FO,,sell,false,75,100,3\n"
    with pytest.warns(UserWarning, match="Skipped 1 rows"):
        assert len(read_trades(io.StringIO(rows))) == 2


@pytest.mark.parametrize("text, message", [
    ("a,b\n1,2\n", "No header row"),
    ("symbol,side,date,qty,price\nA,hold,2025-01-01,1,1\n", "Row 2"),
    ("symbol,side,date,qty,price\nA,buy,2025-01-01,x,1\n", "Row 2 quantity"),
    ("symbol,side,date,qty,price\n\nA,buy,soon,1,1\n", "Row 3 date")])
def test_bad_trade_files(text, message):
    with pytest.raises(AikarException, match=message):
        read_trades(io.StringIO(text))


def cas(kind="EQUITY", opening="0", extra=()):
    def row(on, kind, amount, units):
        return {"date": on, "description": kind, "amount": amount, "units": units, "type": kind}
    return {"folios": [{"folio": "123/45", "schemes": [{
        "scheme": "Some Fund", "isin": "INF000000001", "type": kind, "open": opening,
        "transactions": [
            row("2023-01-02", "PURCHASE_SIP", "9999.50", "100.000"),
            row("2023-01-02", "STAMP_DUTY_TAX", "0.50", None),
            row("2025-06-02", "REDEMPTION", "-6000.00", "-40.000"),
            row("2025-06-02", "STT_TAX", "0.06", None), *(row(*item) for item in extra)]}]}]}


def test_fund_statement(tmp_path):
    path = tmp_path / "cas.json"
    path.write_text(json.dumps(cas()), encoding="utf-8")
    sale, = match_fifo(trades_from_cas(path)).sales
    assert (sale.asset, sale.quantity, sale.cost, sale.proceeds) == (
        "equity mutual fund", 40, 4000, 6000)


def test_fund_statement_warnings():
    with pytest.warns(UserWarning, match="kind of fund"):
        assert trades_from_cas(cas("UNKNOWN"))[0].asset == "other fund"
    with pytest.warns(UserWarning, match="GIFT_OUT"):
        trades_from_cas(cas(extra=[("2025-07-01", "GIFT_OUT", None, "-5")]))
    with pytest.raises(AikarException, match="NSDL and CDSL"):
        trades_from_cas({"accounts": [], "file_type": "NSDL"})
    with pytest.raises(AikarException, match="summary"):
        trades_from_cas({**cas(), "cas_type": "SUMMARY"})
    with pytest.raises(AikarException, match="starts after"):
        trades_from_cas(cas(opening="10.5"))


FORM_26AS = """File Creation Date^Permanent Account Number (PAN)^Financial Year^Name of Assessee
21-07-2026^ABCDE1234F^2025-2026^A PERSON
^PART-I - Details of Tax Deducted at Source^
Sr. No.^Name of Deductor^TAN of Deductor^^^^^Total Amount Paid / Credited(Rs.)^Total Tax Deducted(Rs.)^Total TDS Deposited(Rs.)
1^ACME LTD^MUMA12345B^^^^^1500000.00^90000.00^90000.00
^Sr. No.^Section^Transaction Date^Status of Booking^Date of Booking^Remarks^Amount Paid / Credited(Rs.)^Tax Deducted(Rs.)^TDS Deposited(Rs.)
^1^192^31-Mar-2026^F^10-May-2026^-^1500000.00^90000.00^90000.00
^PART-VI - Details of Tax Collected at Source^
Sr. No.^Name of Collector^TAN of Collector^^^^^Total Amount Paid / Debited(Rs.)^Total Tax Collected(Rs.)^Total TCS Deposited(Rs.)
1^CARS LTD^DELA12345B^^^^^1500000.00^15000.00^15000.00
"""


def test_26as():
    employer, seller = read_26as(io.StringIO(FORM_26AS))
    assert (employer["name"], employer["tan"], employer["tax"]) == ("ACME LTD", "MUMA12345B", 90000)
    assert (employer["sections"], employer["kind"], seller["kind"]) == (["192"], "tds", "tcs")
    with pytest.raises(AikarException, match="No tax credits"):
        read_26as(io.StringIO("something else"))
