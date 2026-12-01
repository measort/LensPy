"""Run strict source/positive checks and require every negative example to fail.

Install the dev and pydantic extras. Pass --pyright to check the same contract
with the installed Pyright package, or --pyright-cli with its index.js.
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TYPING = ROOT / "tests" / "typing"
VERIFICATION = ROOT / "verification" / "a5"


def checked_run(
    command: list[str], *, env: dict[str, str]
) -> subprocess.CompletedProcess[str]:
    """A checker stall is a recorded failure, never an indefinite CI wait."""
    try:
        return subprocess.run(
            command,
            cwd=ROOT,
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired as error:
        stdout = error.stdout or b""
        stderr = error.stderr or b""
        if isinstance(stdout, bytes):
            stdout = stdout.decode(errors="replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode(errors="replace")
        return subprocess.CompletedProcess(
            command, 124, stdout, stderr + "\nChecker exceeded 30 seconds.\n"
        )


def write_report(directory: Path, name: str, report: dict[str, object]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    (directory / name).write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )


def mypy_gate(env: dict[str, str], expected: set[int], report_dir: Path) -> bool:
    with tempfile.TemporaryDirectory(prefix="lenspy-mypy-") as cache:
        options = [
            sys.executable,
            "-m",
            "mypy",
            "--strict",
            "--python-version",
            "3.12",
            "--show-error-codes",
            "--no-error-summary",
            "--no-pretty",
            "--no-incremental",
            "--cache-dir",
            cache,
        ]
        version = checked_run(
            [sys.executable, "-m", "mypy", "--version"],
            env=env,
        )
        if version.returncode:
            print(version.stderr or version.stdout)
            return False
        print("Checking source and positive contracts...", flush=True)
        started = time.perf_counter()
        positive = checked_run(
            [
                *options,
                str(ROOT / "src" / "lenspy"),
                str(TYPING / "positive.py"),
            ],
            env=env,
        )
        positive_seconds = time.perf_counter() - started
        negative_path = TYPING / "negative.py"
        print("Checking required negative diagnostics...", flush=True)
        started = time.perf_counter()
        negative = checked_run(
            [*options, "--follow-imports", "silent", str(negative_path)],
            env=env,
        )
        negative_seconds = time.perf_counter() - started
    actual = {
        int(match.group(1))
        for match in re.finditer(r"negative\.py:(\d+): error:", negative.stdout)
    }
    success = (
        positive.returncode == 0 and negative.returncode == 1 and actual == expected
    )
    positive_tree = ast.parse((TYPING / "positive.py").read_text(encoding="utf-8"))
    positive_assertions = sum(
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "assert_type"
        for node in ast.walk(positive_tree)
    )
    report = {
        "checker": version.stdout.strip(),
        "python_target": "3.12",
        "strict": True,
        "incremental": False,
        "python_hash_seed": env.get("PYTHONHASHSEED", "random"),
        "positive_assert_type_count": positive_assertions,
        "positive_seconds": positive_seconds,
        "negative_seconds": negative_seconds,
        "checked_file_sha256": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(
                [
                    *(ROOT / "src" / "lenspy").glob("*.py"),
                    TYPING / "positive.py",
                    TYPING / "negative.py",
                ]
            )
        },
        "positive_returncode": positive.returncode,
        "positive_stdout": positive.stdout,
        "positive_stderr": positive.stderr,
        "negative_returncode": negative.returncode,
        "negative_stdout": negative.stdout,
        "negative_stderr": negative.stderr,
        "expected_error_lines": sorted(expected),
        "observed_error_lines": sorted(actual),
        "passed": success,
    }
    write_report(report_dir, "mypy.json", report)
    print(version.stdout.strip())
    if positive.stdout or positive.stderr:
        print(positive.stdout + positive.stderr)
    print(negative.stdout + negative.stderr)
    print(f"Expected negative lines: {sorted(expected)}")
    print(f"Observed negative lines: {sorted(actual)}")
    print(f"mypy gate: {'PASS' if success else 'FAIL'}")
    return success


def pyright_gate(
    launcher: list[str], env: dict[str, str], expected: set[int], report_dir: Path
) -> bool:
    command = [
        *launcher,
        "--project",
        str(TYPING / "pyrightconfig.json"),
        "--pythonpath",
        sys.executable,
        "--outputjson",
    ]
    positive = checked_run(command, env=env)
    negative = checked_run([*command, str(TYPING / "negative.py")], env=env)
    try:
        positive_log = json.loads(positive.stdout)
        negative_log = json.loads(negative.stdout)
    except json.JSONDecodeError:
        print(positive.stdout + positive.stderr + negative.stdout + negative.stderr)
        return False
    errors = [
        diagnostic
        for diagnostic in negative_log["generalDiagnostics"]
        if diagnostic["severity"] == "error"
    ]
    actual = {
        diagnostic["range"]["start"]["line"] + 1
        for diagnostic in errors
        if Path(diagnostic["file"]).name == "negative.py"
    }
    source_count = len(list((ROOT / "src" / "lenspy").glob("*.py")))
    success = (
        positive.returncode == 0
        and positive_log["summary"]["filesAnalyzed"] == source_count + 1
        and positive_log["summary"]["errorCount"] == 0
        and negative.returncode == 1
        and actual == expected
        and all(Path(diagnostic["file"]).name == "negative.py" for diagnostic in errors)
    )
    write_report(
        report_dir,
        "pyright.json",
        {
            "strict": True,
            "positive_returncode": positive.returncode,
            "positive": positive_log,
            "positive_stderr": positive.stderr,
            "negative_returncode": negative.returncode,
            "negative": negative_log,
            "negative_stderr": negative.stderr,
            "expected_error_lines": sorted(expected),
            "observed_error_lines": sorted(actual),
            "passed": success,
        },
    )
    print(f"Pyright {positive_log['version']} positive: {positive_log['summary']}")
    if positive_log["generalDiagnostics"]:
        print("Pyright positive diagnostics:")
        for diagnostic in positive_log["generalDiagnostics"]:
            print(
                f"{diagnostic['file']}:{diagnostic['range']['start']['line'] + 1}: "
                f"{diagnostic['severity']}: {diagnostic['message']}"
            )
    print(f"Pyright negative lines: {sorted(actual)}")
    print(f"Pyright gate: {'PASS' if success else 'FAIL'}")
    return success


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    pyright = parser.add_mutually_exclusive_group()
    pyright.add_argument("--pyright", action="store_true", help="run installed Pyright")
    pyright.add_argument("--pyright-cli", type=Path, help="path to Pyright's index.js")
    parser.add_argument("--report-dir", type=Path, default=VERIFICATION)
    args = parser.parse_args()

    env = os.environ.copy()
    env["MYPYPATH"] = str(ROOT / "src")
    expected = {
        number
        for number, line in enumerate(
            (TYPING / "negative.py").read_text(encoding="utf-8").splitlines(), 1
        )
        if "# E:" in line
    }
    report_dir = args.report_dir.resolve()
    mypy_passed = mypy_gate(env, expected, report_dir)
    launcher = (
        ["node", str(args.pyright_cli.resolve())]
        if args.pyright_cli is not None
        else [sys.executable, "-m", "pyright"]
    )
    pyright_passed = not (args.pyright or args.pyright_cli) or pyright_gate(
        launcher, env, expected, report_dir
    )
    return 0 if mypy_passed and pyright_passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
