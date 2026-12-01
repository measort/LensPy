"""Compare checked optics with handwritten loops that return the same issues."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import platform
import sys
from collections.abc import Awaitable, Callable
from dataclasses import replace
from pathlib import Path

import lenspy
from lenspy import Err, Invalid, Issue, Ok, Result, Segment, Valid, Validated, ValidationFailure, each_list

from async_updates import measure


def handwritten_result(callback: Callable[[int], Awaitable[Result[int]]]):
    async def run(source: list[int]) -> Result[list[int]]:
        if not source:
            return Ok(source)
        updated: list[int] = []
        for index, value in enumerate(source):
            result = await callback(value)
            if isinstance(result, Err):
                address = (Segment("index", index), *result.error.path)
                return Err(replace(result.error, path=address))
            updated.append(result.value)
        return Ok(updated)

    return run


def handwritten_validated(callback: Callable[[int], Awaitable[Validated[int]]]):
    async def run(source: list[int]) -> Validated[list[int]]:
        if not source:
            return Valid(source)
        updated: list[int] = []
        issues: list[Issue] = []
        for index, value in enumerate(source):
            result = await callback(value)
            if isinstance(result, Invalid):
                prefix = Segment("index", index)
                issues.extend(replace(issue, path=(prefix, *issue.path)) for issue in result.errors)
            else:
                updated.append(result.value)
        return Invalid(tuple(issues)) if issues else Valid(updated)

    return run


async def benchmark(args: argparse.Namespace) -> dict[str, object]:
    failure = ValidationFailure("negative input", (Segment("validation", "range"),))

    async def result(value: int) -> Result[int]:
        if args.yield_once:
            await asyncio.sleep(0)
        return Err(failure) if value < 0 else Ok(value + 1)

    async def validate(value: int) -> Validated[int]:
        if args.yield_once:
            await asyncio.sleep(0)
        return Invalid((failure,)) if value < 0 else Valid(value + 1)

    optic = each_list(int)
    good = list(range(args.list_size))
    early = good.copy()
    early[1] = -1
    mixed = [-1 if index % 16 == 0 else index for index in good]
    result_ops = {
        "handwritten": lambda: handwritten_result(result),
        "lenspy": lambda: optic.modify_result_async(result),
    }
    validate_ops = {
        "handwritten": lambda: handwritten_validated(validate),
        "lenspy": lambda: optic.modify_validated_async(validate),
    }
    rows: dict[str, object] = {}
    for name, source, factories, iterations in (
        ("result_success", good, result_ops, args.iterations),
        ("result_second_focus_rejects", early, result_ops, args.iterations * 20),
        ("validated_success", good, validate_ops, args.iterations),
        ("validated_one_issue_per_16", mixed, validate_ops, args.iterations),
    ):
        rows[name] = await measure(
            source,
            factories,
            repeats=args.repeats,
            prepare_iterations=1000,
            execute_iterations=iterations,
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--list-size", type=int, default=1000)
    parser.add_argument("--iterations", type=int, default=80)
    parser.add_argument("--repeats", type=int, default=7)
    parser.add_argument("--yield-once", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.list_size < 2 or args.iterations < 1 or args.repeats < 1:
        parser.error("list size must be at least two; iterations and repeats must be positive")

    report = {
        "python": sys.version,
        "platform": platform.platform(),
        "lenspy_version": lenspy.__version__,
        "method": "Identical checked callbacks, replacement structure and issue paths. "
        "Prepared execution and factory preparation timed separately. "
        "sleep(0) adds cooperative scheduling only.",
        "parameters": {key: value for key, value in vars(args).items() if key != "output"},
        "package_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(lenspy.__file__).parent.glob("*.py"))
        },
        "results": asyncio.run(benchmark(args)),
    }
    output = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(output, encoding="utf-8")
    print(output, end="")


if __name__ == "__main__":
    main()
