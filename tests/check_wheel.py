"""Verify a wheel in a fresh, dependency-free virtual environment.

Usage: python tests/check_wheel.py dist/lenspy-0.1.0a7-py3-none-any.whl
The stdlib-only driver installs with --no-index --no-deps, runs the repository's
runtime tests outside the checkout using python -I, and writes wheel-core.json
and wheel-core.txt. A failed installation, contract check, test or timeout exits
with a nonzero status. Each subprocess has a 60-second timeout.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# The worker uses only the installed distribution and Python's standard library.
# unittest adds the absolute tests directory for discovery; it never adds src.
WORKER = r'''
import hashlib
import importlib.metadata
import importlib.util
import json
import re
import sys
import traceback
import unittest
import zipfile
from pathlib import Path

wheel, tests, output = map(Path, sys.argv[1:])
report = {"passed": False, "interpreter": sys.version, "isolated_mode": bool(sys.flags.isolated)}
try:
    import lenspy

    prefix = Path(sys.prefix).resolve()
    origin = Path(lenspy.__file__).resolve()
    distribution = importlib.metadata.distribution("lenspy")
    requirements = distribution.requires or []
    # This dependency-free project currently emits simple extra guards. Reject
    # anything else rather than mistaking a Python/platform guard for an extra.
    non_extra_requirements = [
        requirement for requirement in requirements
        if ";" not in requirement
        or re.fullmatch(r"extra\s*==\s*(['\"])[^'\"]+\1", requirement.split(";", 1)[1].strip()) is None
    ]
    pydantic_available = importlib.util.find_spec("pydantic") is not None
    report.update(
        version=distribution.version,
        module_version=lenspy.__version__,
        import_origin=str(origin),
        environment=str(prefix),
        requires_dist=requirements,
        non_extra_requires_dist=non_extra_requirements,
        pydantic_available=pydantic_available,
    )
    checks = {
        "isolated_mode": bool(sys.flags.isolated),
        "virtual_environment": sys.prefix != sys.base_prefix,
        "import_from_environment": origin.is_relative_to(prefix),
        "metadata_version_matches": distribution.version == lenspy.__version__,
        "no_core_dependencies": not non_extra_requirements,
        "pydantic_absent": not pydantic_available,
        "checkout_src_excluded": str((tests.parent / "src").resolve()) not in sys.path,
        "mit_license_expression": distribution.metadata.get("License-Expression") == "MIT",
        "license_file_declared": "LICENSE" in distribution.metadata.get_all("License-File", []),
    }
    package_hashes = {}
    mismatches = []
    with zipfile.ZipFile(wheel) as archive:
        license_members = [
            name for name in archive.namelist()
            if name.endswith(".dist-info/licenses/LICENSE")
        ]
        checks["license_in_wheel_and_install"] = len(license_members) == 1
        if license_members:
            license_name = license_members[0]
            license_bytes = archive.read(license_name)
            installed_license = Path(distribution.locate_file(license_name)).resolve()
            checks["license_in_wheel_and_install"] = (
                checks["license_in_wheel_and_install"]
                and installed_license.is_relative_to(prefix)
                and installed_license.is_file()
                and installed_license.read_bytes() == license_bytes
                and license_bytes == (tests.parent / "LICENSE").read_bytes()
            )
        members = [
            member for member in archive.infolist()
            if member.filename.startswith("lenspy/") and not member.is_dir()
        ]
        for member in members:
            installed = Path(distribution.locate_file(member.filename)).resolve()
            expected = archive.read(member)
            package_hashes[member.filename] = hashlib.sha256(expected).hexdigest()
            if (
                not installed.is_relative_to(prefix)
                or not installed.is_file()
                or installed.read_bytes() != expected
            ):
                mismatches.append(member.filename)
    checks["wheel_bytes_match_installed"] = bool(package_hashes) and not mismatches
    checks["contains_py_typed"] = (
        "lenspy/py.typed" in package_hashes and (origin.parent / "py.typed").is_file()
    )
    report.update(checks=checks, package_sha256=package_hashes, mismatched_files=mismatches)
    failed_checks = [name for name, passed in checks.items() if not passed]
    if failed_checks:
        raise RuntimeError("Wheel checks failed: " + ", ".join(failed_checks))

    suite = unittest.defaultTestLoader.discover(str(tests), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=1, failfast=True).run(suite)
    report.update(
        tests_total=result.testsRun,
        tests_passed=result.testsRun - len(result.failures) - len(result.errors) - len(result.skipped),
        tests_skipped=len(result.skipped),
        skipped=[{"test": test.id(), "reason": reason} for test, reason in result.skipped],
        failures=len(result.failures),
        errors=len(result.errors),
    )
    module_origins = {
        name: str(Path(module.__file__).resolve())
        for name, module in tuple(sys.modules.items())
        if (name == "lenspy" or name.startswith("lenspy."))
        and getattr(module, "__file__", None) is not None
    }
    report["loaded_package_modules"] = module_origins
    checks["all_imports_from_environment"] = all(
        Path(path).is_relative_to(prefix) for path in module_origins.values()
    )
    report["passed"] = (
        result.wasSuccessful() and report["tests_passed"] > 0 and all(checks.values())
    )
except Exception as error:
    report["error"] = f"{type(error).__name__}: {error}"
    traceback.print_exc()
finally:
    output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
raise SystemExit(0 if report["passed"] else 1)
'''


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wheel", type=Path)
    parser.add_argument("--report-dir", type=Path, default=ROOT / "verification" / "a7")
    args = parser.parse_args()
    wheel = args.wheel.resolve()
    if not wheel.is_file() or wheel.suffix != ".whl":
        parser.error("wheel must be an existing .whl file")
    report_dir = args.report_dir.resolve()
    report_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, object] = {
        "wheel": wheel.name,
        "wheel_sha256": hashlib.sha256(wheel.read_bytes()).hexdigest(),
        "runtime_test_sha256": {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted((ROOT / "tests").glob("test_*.py"))
        },
        "passed": False,
    }
    log: list[str] = []

    def run_step(label: str, command: list[str], directory: Path) -> bool:
        print(label, flush=True)
        log.append(label)
        try:
            result = subprocess.run(
                command,
                cwd=directory,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=60,
                check=False,
            )
            log.extend((result.stdout, result.stderr))
            if result.returncode:
                report["error"] = f"{label}: exited with status {result.returncode}"
                return False
            return True
        except subprocess.TimeoutExpired as error:
            for stream in (error.stdout, error.stderr):
                if stream:
                    log.append(stream.decode(errors="replace") if isinstance(stream, bytes) else stream)
            report["error"] = f"{label}: exceeded 60 seconds"
            return False
        except OSError as error:
            report["error"] = f"{label}: {error}"
            return False

    with tempfile.TemporaryDirectory(prefix="lenspy-wheel-") as temporary:
        directory = Path(temporary)
        environment = directory / "venv"
        executable = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
        worker = directory / "check_installed.py"
        worker.write_text(WORKER, encoding="utf-8")
        worker_report = directory / "installed.json"
        created = run_step(
            "Creating an isolated environment...",
            [
                sys.executable, "-I", "-c",
                "import sys, venv; venv.EnvBuilder(with_pip=True).create(sys.argv[1])",
                str(environment),
            ],
            directory,
        )
        installed = created and run_step(
            "Installing the wheel without indexes or dependencies...",
            [
                str(executable), "-I", "-m", "pip", "--isolated", "install",
                "--no-index", "--no-deps", "--disable-pip-version-check", str(wheel),
            ],
            directory,
        )
        verified = installed and run_step(
            "Checking the installed package and runtime tests...",
            [str(executable), "-I", "-W", "error::RuntimeWarning", str(worker), str(wheel), str(ROOT / "tests"), str(worker_report)],
            directory,
        )
        if worker_report.is_file():
            report.update(json.loads(worker_report.read_text(encoding="utf-8")))
        report["passed"] = bool(verified and report["passed"])

    if report["passed"]:
        summary = (
            f"PASS: {report['tests_passed']} tests passed, "
            f"{report['tests_skipped']} skipped; Pydantic absent; wheel bytes verified."
        )
    else:
        summary = "FAIL: " + str(report.get("error", "installed wheel verification failed"))
    log.append(summary)
    (report_dir / "wheel-core.json").write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    (report_dir / "wheel-core.txt").write_text("\n".join(log) + "\n", encoding="utf-8")
    print(summary, flush=True)
    print(f"Reports: {report_dir / 'wheel-core.json'}", flush=True)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
