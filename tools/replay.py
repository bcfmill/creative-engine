"""Run the complete local protocol on the bundled example. No model calls."""

import json
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from subprocess import run
from tempfile import mkdtemp


def main():
    example = Path(__file__).resolve().parents[1] / "examples" / "fox"
    work = Path(mkdtemp(prefix="creative-engine-")) / "fox"
    for step in ("prepare", "direct", "check"):
        if step == "direct":
            copyfile(example / "directions.json", work / "directions.json")
        elif step == "check":
            copyfile(example / "source.html", work / "source.html")
        run(
            [
                "creative-engine",
                "studio",
                step,
                "--commission",
                str(example / "commission.json"),
                "--work",
                str(work),
            ],
            check=True,
        )
    (output,) = work.glob("check-*/index.html")
    report = json.loads(output.with_name("report.json").read_text())
    if report["errors"] or sha256(output.read_bytes()).hexdigest() != report["sha256"]:
        raise ValueError("Release differs from verified page")
    print(output.as_uri())


if __name__ == "__main__":
    main()
