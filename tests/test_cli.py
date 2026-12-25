import json
import os
import subprocess
import sys

import pytest

from aikar.cli import main


def run(capsys, *args):
    code = main(list(args))
    return code, capsys.readouterr()


def test_tax(capsys):
    code, output = run(capsys, "tax", "--salary", "1500000", "--80c", "150000", "--json")
    data = json.loads(output.out)
    assert (code, data["best"], data["new"]["total_tax"]) == (0, "new", 97500)
    assert data["old"]["deductions"] == {"80C": 150000}
    assert "New regime: ₹97,500" in run(capsys, "tax", "--salary", "1500000")[1].out


def test_gains(capsys, tmp_path):
    path = tmp_path / "trades.csv"
    path.write_text("symbol,side,date,qty,price\nA,buy,2023-01-01,10,100\nA,sell,2025-06-01,10,150\n",
                    encoding="utf-8")
    assert json.loads(run(capsys, "gains", str(path), "--json")[1].out)["long_term"] == 500
    assert "Long-term:  ₹500" in run(capsys, "gains", str(path))[1].out


def test_gains_from_several_files(capsys, tmp_path):
    rows = ("LIQUIDBEES,INF732E01037,buy,2025-05-01,1,100", "LIQUIDBEES,INF732E01037,sell,2025-06-01,1,150")
    paths = []
    for number, row in enumerate(rows):
        paths.append(tmp_path / f"{number}.csv")
        paths[-1].write_text(f"symbol,isin,side,date,qty,price\n{row}\n", encoding="utf-8")
    code, output = run(capsys, "gains", *map(str, paths), "--set", "LIQUIDBEES=debt fund", "--json")
    gain, = json.loads(output.out)["gains"]
    assert (code, gain["section"], gain["gain"], output.err) == (0, "slab", 50, "")
    assert run(capsys, "gains", str(paths[0]), "--set", "nonsense")[0] == 1


def test_take_home(capsys):
    assert len(json.loads(run(capsys, "takehome", "2400000", "--json")[1].out)) == 6
    assert "In hand/month" in run(capsys, "takehome", "2400000")[1].out


def test_file(capsys, tmp_path):
    path = tmp_path / "person.json"
    path.write_text(json.dumps({"age": 30, "salaries": {"gross": 1500000},
                                "taxes_paid": {"tds": 100000}}), encoding="utf-8")
    data = json.loads(run(capsys, "file", str(path), "--json")[1].out)
    assert (data["form"], data["settlement"]["refund"]) == ("ITR-1", 2500)
    text = run(capsys, "file", str(path))[1].out
    assert "Refund: ₹2,500" in text and "If filed on 31 July 2026:" in text


def test_late_return_uses_the_new_regime(capsys, tmp_path):
    path = tmp_path / "person.json"
    path.write_text(json.dumps({"age": 30, "salaries": {"gross": 3000000, "hra_exempt": 900000},
                                "deductions": {"education_loan_interest": 500000}}),
                    encoding="utf-8")
    for filed_on, regime in (("2026-07-31", "old"), ("2026-08-01", "new")):
        output = run(capsys, "file", str(path), "--filed-on", filed_on, "--json")[1].out
        assert json.loads(output)["result"]["regime"] == regime


@pytest.mark.parametrize("args", [
    ("tax", "--salary", "lots"), ("tax", "--salary", "9", "--home-loan-interest", "x"),
    ("gains", "missing.csv"), ("file", "missing.json")])
def test_errors_are_short(capsys, args):
    code, output = run(capsys, *args)
    assert code == 1 and output.err.startswith("Error: ") and output.out == ""


def test_console_without_the_rupee_sign():
    run = subprocess.run([sys.executable, "-m", "aikar", "tax", "--salary", "1500000"],
                         env={**os.environ, "PYTHONIOENCODING": "cp1252"}, capture_output=True)
    assert run.returncode == 0 and b"New regime: ?97,500" in run.stdout
