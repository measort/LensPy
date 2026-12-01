"""Compare prepared LensPy updates with direct Python on identical inputs."""

from __future__ import annotations

import json
import platform
import statistics
import sys
import timeit
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path

import lenspy
from lenspy import (
    Err,
    Invalid,
    MissingStructure,
    Ok,
    Segment,
    Valid,
    ValidationFailure,
    dataclass_field,
    each_list,
    edit_with,
    field,
    item,
    patch,
)


@dataclass(frozen=True)
class Record:
    count: int
    label: str


def increment(value):
    return value + 1


def direct_item(source):
    value = source[2] + 1
    candidate = source.copy()
    candidate[2] = value
    return candidate


def direct_record(source):
    return replace(source, count=source.count + 1)


def direct_rows(source):
    return [{**row, "count": row["count"] + 1} for row in source]


def checked_value(value):
    if value < 0:
        return Err(ValidationFailure("negative"))
    return Ok(value + 1)


def validated_value(value):
    if value < 0:
        return Invalid((ValidationFailure("negative"),))
    return Valid(value + 1)


def direct_result(source):
    candidate = []
    for index, value in enumerate(source):
        if value < 0:
            return Err(ValidationFailure("negative", (Segment("index", index),)))
        candidate.append(value + 1)
    return Ok(candidate) if source else Ok(source)


def direct_result_same_callback(source):
    candidate = []
    for index, value in enumerate(source):
        result = checked_value(value)
        if isinstance(result, Err):
            return Err(replace(result.error, path=(Segment("index", index),)))
        candidate.append(result.value)
    return Ok(candidate) if source else Ok(source)


def direct_validated(source):
    candidate = []
    failures = []
    for index, value in enumerate(source):
        if value < 0:
            failures.append(ValidationFailure("negative", (Segment("index", index),)))
        else:
            candidate.append(value + 1)
    if failures:
        return Invalid(tuple(failures))
    return Valid(candidate) if source else Valid(source)


KEYS = tuple(range(0, 4096, 512))


def direct_patch(source):
    try:
        before = [source[key] for key in KEYS]
    except KeyError as error:
        return Invalid((MissingStructure((Segment("key", error.args[0]),)),))
    changes = {key: value + 1 for key, value in zip(KEYS, before, strict=True)}
    candidate = source.copy()
    candidate.update(changes)
    return Valid(candidate)


def cases():
    numbers = each_list(int)
    result = numbers.modify_result(checked_value)
    validated = numbers.modify_validated(validated_value)
    clean = list(range(256))
    early = [-1, *clean[1:]]
    mixed = [-1 if index % 32 == 0 else index for index in clean]
    return {
        "dict_single": (
            {n: n for n in range(16)},
            direct_item,
            item(2, int).modify(increment),
        ),
        "dataclass_single": (
            Record(10, "keep"),
            direct_record,
            field(dataclass_field(Record, "count", int)).modify(increment),
        ),
        "list_256_dicts": (
            [{"count": n, "extra": 1} for n in clean],
            direct_rows,
            (each_list(dict) >> item("count", int)).modify(increment),
        ),
        "result_256_success": (clean, direct_result, result),
        "result_256_same_callback": (clean, direct_result_same_callback, result),
        "result_first_failure": (early, direct_result, result),
        "validation_256_success": (clean, direct_validated, validated),
        "validation_256_eight_failures": (mixed, direct_validated, validated),
        "patch_dict_4096_eight_edits": (
            {n: n for n in range(4096)},
            direct_patch,
            patch(*(edit_with(item(key, int), increment) for key in KEYS)),
        ),
    }


def measure(source, direct, optic):
    assert direct(source) == optic(source)
    timers = [timeit.Timer(partial(run, source)) for run in (direct, optic)]
    iterations = [timer.autorange()[0] // 5 or 1 for timer in timers]
    samples = [[], []]
    for repeat in range(10):
        order = (0, 1) if repeat % 2 == 0 else (1, 0)
        for index in order:
            count = iterations[index]
            samples[index].append(timers[index].timeit(count) * 1e6 / count)
    direct_us, optic_us = map(statistics.median, samples)
    return {
        "handwritten_us": direct_us,
        "lenspy_us": optic_us,
        "lenspy_over_handwritten": optic_us / direct_us,
        "overhead_us": optic_us - direct_us,
        "iterations_per_sample": dict(zip(("handwritten", "lenspy"), iterations)),
        "samples_us": dict(zip(("handwritten", "lenspy"), samples)),
    }


def main():
    results = {}
    for name, args in cases().items():
        row = results[name] = measure(*args)
        print(
            f"{name:34} {row['handwritten_us']:9.3f} -> "
            f"{row['lenspy_us']:9.3f} us  ({row['lenspy_over_handwritten']:.2f}x)",
            flush=True,
        )
    report = {
        "python": sys.version,
        "platform": platform.platform(),
        "lenspy_version": lenspy.__version__,
        "lenspy_origin": lenspy.__file__,
        "method": "Prepared callables, median of 10 alternating timed samples. "
        "Source, result values, and error paths are equal per case. "
        "The handwritten implementation specializes the increment and input shape.",
        "results": results,
    }
    path = (
        Path(__file__).resolve().parents[1] / "verification/a2/against-handwritten.json"
    )
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
