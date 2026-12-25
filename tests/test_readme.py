"""Runs the Python examples in the documents and compares printed values with their comments."""
import re
from pathlib import Path

import pytest

from aikar import Salary, Taxpayer, compute_tax
from aikar.cli import main

ROOT = Path(__file__).parent.parent


@pytest.mark.parametrize("name, examples", [("README.md", 7), ("docs/guide.md", 15)])
def test_examples(capsys, name, examples):
    names = {}
    checked = 0
    for block in re.findall(r"```python\n(.*?)```", (ROOT / name).read_text(encoding="utf-8"), re.S):
        exec(block, names)
        printed = iter(capsys.readouterr().out.splitlines())
        for expected in re.findall(r"^print\(.*\) +# (.*)$", block, re.M):
            assert expected in printed  # moves the iterator on, so the order counts too
            checked += 1
    assert checked >= examples


def test_readme_commands(capsys, monkeypatch, tmp_path):
    (tmp_path / "my-trades.csv").write_text(
        "symbol,trade_date,trade_type,quantity,price\nINFY,2023-04-03,buy,10,1400\n"
        "INFY,2025-06-10,sell,4,1600\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    commands = re.findall(r"^aikar (.*)$", readme, re.M)
    assert [command.split()[0] for command in commands] == ["tax", "takehome", "gains"]
    for command in commands:
        assert main(command.split()) == 0
        output = capsys.readouterr().out
        if command.startswith("tax"):
            assert "\n".join(output.splitlines()[:3]) in readme


def test_readme_shows_the_real_explanation():
    text = compute_tax(Taxpayer(age=30, salaries=Salary(1500000)), "2025-26", "new").explain()
    assert text.strip() in (ROOT / "README.md").read_text(encoding="utf-8")
