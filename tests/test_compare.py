import json
from hashlib import sha256
from pathlib import Path
from runpy import run_path

import pytest

compare = run_path(str(Path(__file__).parents[1] / "tools/compare.py"))["compare"]


def test_comparison_preserves_denominator_and_checks_inputs(tmp_path):
    def run(name, ok):
        path = tmp_path / name
        (path / "primary").mkdir(parents=True)
        (path / "primary/receipt.json").write_text(
            json.dumps({"commission": "same", "visual_input": False})
        )
        (path / "receipt.json").write_text(
            json.dumps(
                {
                    "model": name,
                    "phase": "accepted" if ok else "needs_review",
                    "spent_usd": 0,
                    "sha256": sha256(b"demo").hexdigest(),
                }
            )
        )
        if ok:
            (path / "index.html").write_bytes(b"demo")
        return path

    a, b = run("one", True), run("two", False)
    rows = compare([a, b], tmp_path / "blind")
    assert len(rows) == 2 and sum("sample" in row for row in rows) == 1
    assert (tmp_path / "blind/review/sample-01.html").read_bytes() == b"demo"
    (b / "primary/receipt.json").write_text(
        json.dumps({"commission": "changed", "visual_input": False})
    )
    with pytest.raises(ValueError, match="Match commission"):
        compare([a, b], tmp_path / "changed")
    (a / "index.html").write_bytes(b"manual")
    with pytest.raises(ValueError, match="Changed page"):
        compare([a, b], tmp_path / "edited")
