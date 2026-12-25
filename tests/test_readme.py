"""Runs the README's Python examples and compares printed values with the comments beside them."""
import re
from pathlib import Path

README = Path(__file__).parent.parent / "README.md"


def test_examples(capsys):
    names = {}
    checked = 0
    for block in re.findall(r"```python\n(.*?)```", README.read_text(encoding="utf-8"), re.S):
        exec(block, names)
        printed = iter(capsys.readouterr().out.splitlines())
        for expected in re.findall(r"^print\(.*\)  # (.*)$", block, re.M):
            assert expected in printed  # moves the iterator on, so the order counts too
            checked += 1
    assert checked >= 15
