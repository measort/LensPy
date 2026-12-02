"""Compare repeated traversal/rebuild with a shared Field/Each plan."""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
from dataclasses import asdict
from pathlib import Path
from time import perf_counter_ns

from plan import EACH, Field, Operation, SharedPlan, apply_sequential


PREFIX = (Field("sections"), EACH, Field("blocks"), EACH)
PATHS = tuple(
    (*PREFIX, Field("text" if index == 0 else f"text_{index}"))
    for index in range(8)
)


def make_document(sections: int, blocks: int) -> dict:
    return {
        "sections": [
            {
                "name": f"section-{section}",
                "blocks": [
                    {
                        "text": f"{section}:{block}:0",
                        **{
                            f"text_{index}": f"{section}:{block}:{index}"
                            for index in range(1, 8)
                        },
                        "metadata": {"stable": True},
                    }
                    for block in range(blocks)
                ],
            }
            for section in range(sections)
        ]
    }


def make_operations(count: int) -> tuple[Operation, ...]:
    def suffix(value: object, marker: str) -> object:
        return value + marker  # type: ignore[operator]
    return tuple(
        Operation(
            PATHS[index],
            lambda value, marker=f"<{index}>": suffix(value, marker),
            f"append-{index}",
        )
        for index in range(count)
    )


def time_call(function, iterations: int) -> float:
    start = perf_counter_ns()
    for _ in range(iterations):
        function()
    return (perf_counter_ns() - start) / iterations / 1000


def run_case(sections: int, blocks: int, transform_count: int, samples: int, iterations: int) -> dict:
    source = make_document(sections, blocks)
    operations = make_operations(transform_count)
    plan_start = perf_counter_ns()
    plan = SharedPlan(operations)
    plan_prepare_us = (perf_counter_ns() - plan_start) / 1000

    expected, sequential_stats = apply_sequential(source, operations)
    actual, shared_stats = plan.execute_with_stats(source)
    assert actual == expected
    assert source == make_document(sections, blocks)

    sequential_samples = []
    shared_samples = []
    for _ in range(samples):
        sequential_samples.append(time_call(lambda: apply_sequential(source, operations)[0], iterations))
        shared_samples.append(time_call(lambda: plan.execute(source), iterations))

    return {
        "sections": sections,
        "blocks_per_section": blocks,
        "focuses_per_path": sections * blocks,
        "transforms": transform_count,
        "distinct_leaf_paths": transform_count,
        "prepare_us": plan_prepare_us,
        "sequential_samples_us": sequential_samples,
        "shared_samples_us": shared_samples,
        "sequential_median_us": statistics.median(sequential_samples),
        "shared_median_us": statistics.median(shared_samples),
        "speedup": statistics.median(sequential_samples) / statistics.median(shared_samples),
        "sequential_stats": asdict(sequential_stats),
        "shared_stats": asdict(shared_stats),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.samples < 1 or args.iterations < 1:
        parser.error("samples and iterations must be positive")

    rows = [
        run_case(sections, blocks, transforms, args.samples, args.iterations)
        for sections, blocks in ((8, 16), (16, 32), (32, 64))
        for transforms in (1, 2, 4, 8)
    ]
    report = {
        "python": sys.version,
        "platform": platform.platform(),
        "processor": platform.processor(),
        "method": "Median of repeated complete executions; plan preparation timed separately; correctness and source preservation checked before timing. Each transform targets a distinct leaf field under the same nested sections/blocks Each prefix. Pure built-in dict/list fixture only.",
        "parameters": vars(args) | {"output": str(args.output) if args.output else None},
        "cases": rows,
    }
    payload = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
