"""Runs the Python examples in the documents and compares printed values with their comments."""
import re
from pathlib import Path

import pytest

from aikar import Salary, Taxpayer, compute_tax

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


def test_readme_shows_the_real_explanation():
    text = compute_tax(Taxpayer(age=30, salaries=Salary(1500000)), "2025-26", "new").explain()
    assert text.strip() in (ROOT / "README.md").read_text(encoding="utf-8")
