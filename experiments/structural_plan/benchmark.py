"""Compare LensPy, sequential, shared-plan, and handwritten execution."""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
from dataclasses import asdict
from pathlib import Path
from time import perf_counter_ns

SOURCE_ROOT = Path(__file__).resolve().parents[2] / "src"
sys.path.insert(0, str(SOURCE_ROOT))

from lenspy import each_list, item
from plan import EACH, Field, Operation, SharedPlan, Stats, apply_sequential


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
            assume_pure_total=True,
        )
        for index in range(count)
    )


def make_lenspy_updates(operations: tuple[Operation, ...]):
    updates = []
    for operation in operations:
        key = operation.path[-1].key
        focus = (
            item("sections", list[dict[str, object]])
            >> each_list(dict[str, object])
            >> item("blocks", list[dict[str, object]])
            >> each_list(dict[str, object])
            >> item(key, str)
        )
        updates.append(focus.modify(operation.transform))
    return tuple(updates)


def apply_lenspy(source: object, updates) -> object:
    result = source
    for update in updates:
        result = update(result)
    return result


def apply_handwritten_fused(
    source: dict, operations: tuple[Operation, ...]
) -> tuple[dict, Stats]:
    """Known-shape lower bound; callback reordering is safe for this pure fixture."""
    stats = Stats()
    source_sections = source["sections"]
    stats.dict_reads += 1
    updated_sections = None

    for section_index, section in enumerate(source_sections):
        stats.list_visits += 1
        source_blocks = section["blocks"]
        stats.dict_reads += 1
        updated_blocks = None

        for block_index, block in enumerate(source_blocks):
            stats.list_visits += 1
            updated_block = None
            for operation in operations:
                key = operation.path[-1].key
                stats.dict_reads += 1
                stats.focuses += 1
                original = block[key]
                updated = operation.transform(original)
                if updated is not original:
                    if updated_block is None:
                        updated_block = block.copy()
                    updated_block[key] = updated

            if updated_block is not None:
                if updated_blocks is None:
                    updated_blocks = source_blocks[:block_index]
                updated_blocks.append(updated_block)
            elif updated_blocks is not None:
                updated_blocks.append(block)

        if updated_blocks is not None:
            updated_section = section.copy()
            updated_section["blocks"] = updated_blocks
            if updated_sections is None:
                updated_sections = source_sections[:section_index]
            updated_sections.append(updated_section)
            stats.dict_rebuilds += len(source_blocks) + 1
            stats.list_rebuilds += 1
        elif updated_sections is not None:
            updated_sections.append(section)

    if updated_sections is None:
        return source, stats
    result = source.copy()
    result["sections"] = updated_sections
    stats.dict_rebuilds += 1
    stats.list_rebuilds += 1
    return result, stats


def time_call(function, iterations: int) -> float:
    start = perf_counter_ns()
    for _ in range(iterations):
        function()
    return (perf_counter_ns() - start) / iterations / 1000


def run_case(sections: int, blocks: int, transform_count: int, samples: int, iterations: int) -> dict:
    source = make_document(sections, blocks)
    operations = make_operations(transform_count)

    plan_start = perf_counter_ns()
    stage_plan = SharedPlan(operations)
    stage_prepare_us = (perf_counter_ns() - plan_start) / 1000
    fusion_start = perf_counter_ns()
    fusion_plan = SharedPlan(operations, strategy="pure_fusion")
    fusion_prepare_us = (perf_counter_ns() - fusion_start) / 1000
    lenspy_start = perf_counter_ns()
    lenspy_updates = make_lenspy_updates(operations)
    lenspy_prepare_us = (perf_counter_ns() - lenspy_start) / 1000

    expected, sequential_stats = apply_sequential(source, operations)
    stage_result, stage_stats = stage_plan.execute_with_stats(source)
    fusion_result, fusion_stats = fusion_plan.execute_with_stats(source)
    lenspy_result = apply_lenspy(source, lenspy_updates)
    handwritten, handwritten_stats = apply_handwritten_fused(source, operations)
    assert stage_result == fusion_result == lenspy_result == expected == handwritten
    assert source == make_document(sections, blocks)

    factories = {
        "sequential": lambda: apply_sequential(source, operations)[0],
        "lenspy": lambda: apply_lenspy(source, lenspy_updates),
        "stage_shared": lambda: stage_plan.execute(source),
        "pure_fusion": lambda: fusion_plan.execute(source),
        "handwritten_fused": lambda: apply_handwritten_fused(source, operations)[0],
    }
    samples_by_lane = {name: [] for name in factories}
    names = tuple(factories)
    for sample in range(samples):
        offset = sample % len(names)
        order = names[offset:] + names[:offset]
        for name in order:
            samples_by_lane[name].append(time_call(factories[name], iterations))

    medians = {name: statistics.median(values) for name, values in samples_by_lane.items()}
    return {
        "sections": sections,
        "blocks_per_section": blocks,
        "focuses_per_path": sections * blocks,
        "transforms": transform_count,
        "distinct_leaf_paths": transform_count,
        "prepare_us": {
            "lenspy": lenspy_prepare_us,
            "stage_shared": stage_prepare_us,
            "pure_fusion": fusion_prepare_us,
        },
        "samples_us": samples_by_lane,
        "median_us": medians,
        "speedup_vs_sequential": {
            name: medians["sequential"] / value for name, value in medians.items()
        },
        "sequential_stats": asdict(sequential_stats),
        "stage_shared_stats": asdict(stage_stats),
        "pure_fusion_stats": asdict(fusion_stats),
        "handwritten_fused_stats": asdict(handwritten_stats),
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
        "method": "Median of repeated complete executions; plan preparation timed separately; correctness and source preservation checked before timing. Each transform targets a distinct leaf field under the same nested sections/blocks Each prefix. handwritten_fused is an application-specific lower bound for pure, total, independent callbacks; it intentionally uses focus-major callback order. Pure built-in dict/list fixture only.",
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
