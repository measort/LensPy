"""Run the same type contracts under each checker and record expected failures."""

import argparse
import importlib.metadata as metadata
import json
import platform
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = ["witness.py", "selector.py", "selector_contract.py", "negative.py"]
EXPECTED = {
    ("negative.py", n)
    for n, line in enumerate((HERE / "negative.py").read_text().splitlines(), 1)
    if "# E:" in line
}
ERROR = re.compile(r"([^\\/:\n]+\.py):(\d+)(?::\d+)?:? (?:- )?error(?:\[|:)")


def check(command: list[str]) -> dict[str, object]:
    process = subprocess.run(
        [sys.executable, "-m", *command, *FILES],
        cwd=HERE,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        timeout=90,
    )
    log = re.sub(re.escape(str(HERE)), ".", process.stdout + process.stderr, flags=re.IGNORECASE)
    errors = {(name.strip(), int(line)) for name, line in ERROR.findall(log)}
    return {
        "args": command + FILES,
        "exit_code": process.returncode,
        "output": log,
        "passed": process.returncode == 1 and errors == EXPECTED,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = {}
    for target in ("3.12", "3.13", "3.14", "3.15"):
        mypy = ["mypy", "--strict", "--no-incremental", "--python-version", target]
        rows[f"mypy {target}"] = check(mypy)
        if target == "3.12":
            rows["mypy 3.12 explicit flag"] = check([*mypy, "--enable-incomplete-feature=TypeForm"])
        rows[f"pyright {target}"] = check([
            "pyright", "--project", "pyrightconfig.json",
            "--pythonpath", sys.executable, "--pythonversion", target,
        ])
        rows[f"ty {target}"] = check([
            "ty", "check", "--python", sys.executable, "--python-version", target,
            "--output-format", "concise", "--extra-search-path", ".",
        ])
    report = {
        "host_python": platform.python_version(),
        "packages": {
            name: metadata.version(name)
            for name in ("mypy", "pyright", "ty", "pydantic", "typing-extensions", "SQLAlchemy")
        },
        "expected": sorted(EXPECTED),
        "checks": rows,
    }
    # Keep executable paths portable in the checked-in records.
    data = json.dumps(report, indent=2, ensure_ascii=False)
    data = data.replace(json.dumps(sys.executable)[1:-1], "<python>")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(data + "\n", encoding="utf-8", newline="\n")
    for name, result in rows.items():
        print(f"{name}: {'PASS' if result['passed'] else 'FAIL'}")
    return int(any(not result["passed"] for result in rows.values()))


if __name__ == "__main__":
    raise SystemExit(main())
