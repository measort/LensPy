"""Compare sequential async update overhead with equivalent handwritten code.

Run against an installed checkout, or use ``PYTHONPATH=src python
benchmarks/async_updates.py``. ``--yield-once`` adds a scheduling-only callback
using sleep(0); neither callback models real I/O or concurrent throughput.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import hashlib
import json
import platform
import statistics
import sys
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

import lenspy
from lenspy import Err, Invalid, Ok, Valid, each_list, item

type Action = Callable[[Any], Awaitable[Any]]
type Factory = Callable[[], Action]


async def increment(value: int) -> int:
    return value + 1


async def increment_yield(value: int) -> int:
    await asyncio.sleep(0)
    return value + 1


def direct_deep(callback: Action) -> Action:
    async def run(source: Any) -> Any:
        outer = source["outer"]
        middle = outer["middle"]
        inner = middle["inner"]
        value = await callback(inner["value"])
        new_inner = inner.copy()
        new_inner["value"] = value
        new_middle = middle.copy()
        new_middle["inner"] = new_inner
        new_outer = outer.copy()
        new_outer["middle"] = new_middle
        result = source.copy()
        result["outer"] = new_outer
        return result

    return run


def direct_list(callback: Action) -> Action:
    async def run(source: Any) -> Any:
        if not source:
            return source
        result = []
        for value in source:
            result.append(await callback(value))
        return result

    return run


def summarize(samples: dict[str, list[float]], iterations: int) -> dict[str, Any]:
    medians = {name: statistics.median(values) for name, values in samples.items()}
    return {
        "iterations_per_sample": iterations,
        "samples_us": samples,
        "median_us": medians,
        "ratio_to_handwritten": {
            name: value / medians["handwritten"] for name, value in medians.items()
        },
    }


async def measure(
    source: Any,
    factories: dict[str, Factory],
    *,
    repeats: int,
    prepare_iterations: int,
    execute_iterations: int,
) -> dict[str, Any]:
    # Prepare once for execution measurements. No preparation, assertion or
    # event-loop startup is included in the timed execution loops.
    operations = {name: factory() for name, factory in factories.items()}
    original = copy.deepcopy(source)
    expected = await operations["handwritten"](source)
    for run in operations.values():
        assert await run(source) == expected
        assert source == original
        for _ in range(min(execute_iterations, 10)):
            await run(source)

    preparation: dict[str, list[float]] = {name: [] for name in factories}
    execution: dict[str, list[float]] = {name: [] for name in factories}
    names = list(factories)
    for repeat in range(repeats):
        # Rotate the first implementation to reduce consistent ordering bias.
        offset = repeat % len(names)
        for name in names[offset:] + names[:offset]:
            factory = factories[name]
            start = time.perf_counter_ns()
            for _ in range(prepare_iterations):
                factory()
            elapsed = time.perf_counter_ns() - start
            preparation[name].append(elapsed / prepare_iterations / 1000)

            run = operations[name]
            start = time.perf_counter_ns()
            for _ in range(execute_iterations):
                await run(source)
            elapsed = time.perf_counter_ns() - start
            execution[name].append(elapsed / execute_iterations / 1000)

    assert source == original
    return {
        "preparation": summarize(preparation, prepare_iterations),
        "execution": summarize(execution, execute_iterations),
    }


async def benchmark(args: argparse.Namespace) -> dict[str, Any]:
    deep = item("outer", dict) >> item("middle", dict) >> item("inner", dict) >> item("value", int)
    numbers = each_list(int)
    deep_source = {
        "outer": {"middle": {"inner": {"value": 1, "keep": []}, "keep": []}, "keep": []},
        "keep": [],
    }
    scenarios = (
        ("dict_depth_4", deep_source, deep, direct_deep, args.deep_iterations, 1),
        (f"list_{args.list_size}", list(range(args.list_size)), numbers, direct_list, args.list_iterations, args.list_size),
    )
    callbacks: dict[str, Action] = {"no_io": increment}
    if args.yield_once:
        callbacks["sleep0_scheduling"] = increment_yield

    results: dict[str, Any] = {}
    for mode, callback in callbacks.items():
        results[mode] = {}
        for name, source, optic, direct, iterations, foci in scenarios:
            factories = {
                "handwritten": lambda: direct(callback),
                "fast": lambda: optic.modify_async(callback, backend="fast"),
                "reference": lambda: optic.modify_async(callback, backend="reference"),
            }
            row = await measure(
                source,
                factories,
                repeats=args.repeats,
                prepare_iterations=args.prepare_iterations,
                execute_iterations=iterations,
            )
            row["focus_count"] = foci
            results[mode][name] = row

    # Async checked paths use the same awaitable callback and input. This
    # isolates the result/validation interpreter overhead from scheduling.
    checked_optic = each_list(int)
    checked_source = list(range(args.list_size))

    async def result_callback(value):
        return Ok(value + 1)

    async def validation_callback(value):
        return Valid(value + 1)

    async def handwritten_result(source):
        output = []
        for value in source:
            outcome = await result_callback(value)
            if isinstance(outcome, Err):
                return outcome
            output.append(outcome.value)
        return Ok(output) if source else Ok(source)

    async def handwritten_validated(source):
        output = []
        errors = []
        for value in source:
            outcome = await validation_callback(value)
            if isinstance(outcome, Invalid):
                errors.extend(outcome.errors)
            else:
                output.append(outcome.value)
        return Invalid(tuple(errors)) if errors else Valid(output if source else source)

    results["async_checked"] = {}
    for name, factory, direct in (
        (
            "result",
            lambda backend: checked_optic.modify_result_async(
                result_callback, backend=backend
            ),
            handwritten_result,
        ),
        (
            "validated",
            lambda backend: checked_optic.modify_validated_async(
                validation_callback, backend=backend
            ),
            handwritten_validated,
        ),
    ):
        factories = {
            "handwritten": lambda: direct,
            "fast": lambda f=factory: f("fast"),
            "reference": lambda f=factory: f("reference"),
        }
        operations = {key: value() for key, value in factories.items()}
        expected = await operations["handwritten"](checked_source)
        for operation in operations.values():
            assert await operation(checked_source) == expected
        samples = {key: [] for key in operations}
        names = list(operations)
        for repeat in range(args.repeats):
            offset = repeat % len(names)
            for key in names[offset:] + names[:offset]:
                start = time.perf_counter_ns()
                for _ in range(args.list_iterations):
                    await operations[key](checked_source)
                samples[key].append(
                    (time.perf_counter_ns() - start) / args.list_iterations / 1000
                )
        medians = {key: statistics.median(value) for key, value in samples.items()}
        results["async_checked"][name] = {
            "iterations_per_sample": args.list_iterations,
            "samples_us": samples,
            "median_us": medians,
            "ratio_to_handwritten": {
                key: value / medians["handwritten"] for key, value in medians.items()
            },
            "focus_count": args.list_size,
        }
    return results


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--deep-iterations", type=int, default=2000)
    parser.add_argument("--list-iterations", type=int, default=40)
    parser.add_argument("--prepare-iterations", type=int, default=1000)
    parser.add_argument("--list-size", type=int, default=1000)
    parser.add_argument("--yield-once", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    for name in ("repeats", "deep_iterations", "list_iterations", "prepare_iterations", "list_size"):
        if getattr(args, name) < 1:
            parser.error(f"--{name.replace('_', '-')} must be positive")

    results = asyncio.run(benchmark(args))
    report = {
        "python": sys.version,
        "platform": platform.platform(),
        "lenspy_version": lenspy.__version__,
        "lenspy_origin": lenspy.__file__,
        "method": "One event loop; sequential awaits; median of rotated timed samples. "
        "Preparation measures modify_async or handwritten closure creation, excluding optic, "
        "source and callback construction. Execution uses already prepared callables and "
        "the same callback, source shape and result values. sleep(0) is scheduling, not I/O. "
        "These microbenchmarks do not predict arbitrary async workload performance.",
        "parameters": {key: value for key, value in vars(args).items() if key != "output"},
        "package_sha256": {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in sorted(Path(lenspy.__file__).parent.glob("*.py"))
        },
        "benchmark_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        "results": results,
    }
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
