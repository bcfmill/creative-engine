"""Prepare a local, label-blind comparison from matched web-auto runs."""

import argparse
import json
from hashlib import sha256
from pathlib import Path
from random import SystemRandom


def compare(paths, destination):
    if len(paths) < 2 or len({p.resolve() for p in paths}) != len(paths):
        raise ValueError("Provide at least two different run folders")
    items = []
    fingerprints = set()
    for path in paths:
        record = json.loads((path / "receipt.json").read_text())
        primary = json.loads((path / "primary/receipt.json").read_text())
        fingerprints.add((primary["commission"], primary["visual_input"]))
        details = {k: record[k] for k in ("model", "phase", "spent_usd")}
        page = None
        if record["phase"] == "accepted":
            page = (path / "index.html").read_bytes()
            if sha256(page).hexdigest() != record["sha256"]:
                raise ValueError("Changed page")
        items.append((details, page))
    if len(fingerprints) != 1:
        raise ValueError("Match commission, photographs and input mode")
    SystemRandom().shuffle(items)
    destination.mkdir(parents=True, exist_ok=False)
    samples = destination / "review"
    samples.mkdir()
    key = []
    for details, page in items:
        if page is not None:
            name = f"sample-{len(list(samples.iterdir())) + 1:02}.html"
            (samples / name).write_bytes(page)
            details["sample"] = name
        key.append(details)
    (destination / "key.json").write_text(json.dumps(key, indent=2))
    return key


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("runs", nargs="+", type=Path)
    args = parser.parse_args()
    rows = compare(args.runs, args.destination)
    print(
        f"{sum('sample' in r for r in rows)}/{len(rows)} eligible. Keep key.json private during review."
    )
