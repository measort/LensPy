"""Historical a1/a2 comparison; the wide-dict row changes algorithms.

The eight-edit row compares eight sequential a1 modifications with one a2 Patch.
It measures the benefit of batching reconstruction, not isolated interpreter
overhead. For current callback-controlled and inlined handwritten baselines use
effect_interpretation.py; this script is retained to reproduce the a2 report.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import statistics
import subprocess
import sys
import timeit
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Record:
    count: int
    name: str


def bump(value: int) -> int:
    return value + 1


def cases(package: Any) -> dict[str, tuple[Callable[[], object], int]]:
    dict_source = {index: index for index in range(16)}
    dict_update = package.item(2, int).modify(bump)
    assert dict_update(dict_source)[2] == 3

    rows = [{"count": index, "other": 0} for index in range(256)]
    list_update = (package.each_list(dict) >> package.item("count", int)).modify(bump)
    assert list_update(rows) == [
        {"count": index + 1, "other": 0} for index in range(256)
    ]

    record = Record(10, "same")
    record_update = package.field(package.dataclass_field(Record, "count", int)).modify(
        bump
    )
    assert record_update(record) == Record(11, "same")

    wide = {index: index for index in range(4096)}
    selected = [package.item(index, int) for index in range(0, 4096, 512)]
    if package.__version__ == "0.1.0a1":
        updates = [optic.modify(bump) for optic in selected]

        def edit_wide() -> object:
            candidate = wide
            for update in updates:
                candidate = update(candidate)
            return candidate
    else:
        batch = package.patch(*(package.edit_with(optic, bump) for optic in selected))

        def edit_wide() -> object:
            return batch(wide).value

    expected = wide.copy()
    for index in range(0, 4096, 512):
        expected[index] += 1
    assert edit_wide() == expected and wide[0] == 0
    return {
        "dict_item_16": (lambda: dict_update(dict_source), 250_000),
        "list_256_dict_items": (lambda: list_update(rows), 3_000),
        "dataclass_single_field": (lambda: record_update(record), 80_000),
        "eight_edits_on_dict_4096": (edit_wide, 2_000),
    }


def measure(path: str) -> dict[str, object]:
    sys.path.insert(0, path)
    import lenspy

    samples: dict[str, list[float]] = {}
    iterations: dict[str, int] = {}
    for name, (call, count) in cases(lenspy).items():
        timer = timeit.Timer(call)
        timer.timeit(number=count // 5)
        samples[name] = [
            seconds * 1_000_000 / count for seconds in timer.repeat(5, count)
        ]
        iterations[name] = count
    return {
        "version": lenspy.__version__,
        "import_origin": lenspy.__file__,
        "samples_us_per_operation": samples,
        "iterations": iterations,
    }


def worker(path: Path) -> Any:
    completed = subprocess.run(
        [sys.executable, "-B", __file__, "--measure", str(path)],
        check=True,
        capture_output=True,
        encoding="utf-8",
    )
    return json.loads(completed.stdout)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("baseline_zip", nargs="?", type=Path)
    parser.add_argument("--measure", help=argparse.SUPPRESS)
    parser.add_argument(
        "--output", type=Path, default=ROOT / "verification/a2/benchmark.json"
    )
    args = parser.parse_args()
    if args.measure is not None:
        print(json.dumps(measure(args.measure)))
        return
    if args.baseline_zip is None:
        parser.error("pass the original a1 source ZIP")

    archive = args.baseline_zip.resolve()
    baseline = archive / "lenspy" / "src"
    current = ROOT / "src"
    old_first, new_first, new_second, old_second = (
        worker(path) for path in (baseline, current, current, baseline)
    )
    assert old_first["version"] == old_second["version"] == "0.1.0a1"
    assert new_first["version"] == new_second["version"] == "0.1.0a2"

    results = {}
    for name in old_first["iterations"]:

        def median(one, two):
            return statistics.median(
                one["samples_us_per_operation"][name]
                + two["samples_us_per_operation"][name]
            )

        old_us = median(old_first, old_second)
        new_us = median(new_first, new_second)
        results[name] = {
            "a1_us": old_us,
            "a2_us": new_us,
            "a2_over_a1": new_us / old_us,
        }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    report = {
        "python": sys.version,
        "platform": platform.platform(),
        "baseline_zip_sha256": hashlib.sha256(archive.read_bytes()).hexdigest(),
        "description": "Prepared operations, median of ten timed loops. Wide dict uses eight "
        "disjoint sequential modifications in a1 and one patch in a2.",
        "results": results,
        "runs": [old_first, new_first, new_second, old_second],
    }
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()
