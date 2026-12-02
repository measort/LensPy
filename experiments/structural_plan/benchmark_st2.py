"""Measure construction and repeated execution of ST-2 on the ST-1 fixture."""
from __future__ import annotations

import argparse
import gc
import json
import platform
import statistics
import sys
from collections.abc import Callable
from functools import partial
from pathlib import Path
from time import get_clock_info

from benchmark import make_document, make_operations, time_call
from lenspy import each_list, item
from plan import EACH, Field, Operation, SharedPlan, apply_sequential
from st2 import compile_program
from st2_controls import counter_free_shared_plan


def structural_operations(edits):
    prefix = (Field("sections"), EACH, Field("blocks"), EACH)
    return tuple(
        Operation((*prefix, Field(key)), transform, key, assume_pure_total=True)
        for key, transform in edits
    )


def lenspy_updates(edits):
    prefix = (
        item("sections", list[dict[str, object]])
        >> each_list(dict[str, object])
        >> item("blocks", list[dict[str, object]])
        >> each_list(dict[str, object])
    )
    updates = tuple(
        (prefix >> item(key, str)).modify(transform, backend="fast")
        for key, transform in edits
    )

    def execute(source):
        for update in updates:
            source = update(source)
        return source

    return execute


def handwritten(edits):
    """Known shape, valid input, all target strings change on every call."""
    keys, callbacks = zip(*edits, strict=True)
    if keys == ("text",):
        (first,) = callbacks

        def edit_block(block):
            result = block.copy()
            result["text"] = first(block["text"])
            return result
    elif keys == ("text", "text_1", "text_2", "text_3", "text_4", "text_5", "text_6", "text_7"):
        a, b, c, d, e, f, g, h = callbacks

        def edit_block(block):
            result = block.copy()
            result["text"] = a(block["text"])
            result["text_1"] = b(block["text_1"])
            result["text_2"] = c(block["text_2"])
            result["text_3"] = d(block["text_3"])
            result["text_4"] = e(block["text_4"])
            result["text_5"] = f(block["text_5"])
            result["text_6"] = g(block["text_6"])
            result["text_7"] = h(block["text_7"])
            return result
    else:
        raise ValueError("the handwritten programs cover one or eight fixture fields")

    def execute(source):
        sections = []
        for section in source["sections"]:
            updated = section.copy()
            updated["blocks"] = [edit_block(block) for block in section["blocks"]]
            sections.append(updated)
        result = source.copy()
        result["sections"] = sections
        return result

    return execute


def factories(edits, counter_free):
    def interpreted(cls, strategy):
        return cls(structural_operations(edits), strategy=strategy).execute

    def compiled(strategy):
        return compile_program(structural_operations(edits), strategy=strategy)

    return {
        "lenspy_updates": partial(lenspy_updates, edits),
        "st1_stage": partial(interpreted, SharedPlan, "stage"),
        "st1_pure": partial(interpreted, SharedPlan, "pure_fusion"),
        "st1_stage_no_counters": partial(interpreted, counter_free, "stage"),
        "st1_pure_no_counters": partial(interpreted, counter_free, "pure_fusion"),
        "compiled_stage": partial(compiled, "stage"),
        "compiled_pure": partial(compiled, "pure_fusion"),
        "handwritten": partial(handwritten, edits),
    }


def measure(calls: dict[str, Callable], samples: int, iterations: int):
    for call in calls.values():
        call()
        call()
    raw = {name: [] for name in calls}
    names = list(calls)
    for sample in range(samples):
        offset = sample % len(names)
        for name in names[offset:] + names[:offset]:
            gc.collect()
            raw[name].append(time_call(calls[name], iterations))
    return {
        "samples_us": raw,
        "median_us": {name: statistics.median(values) for name, values in raw.items()},
    }


def verify(run, source, expected, original, name):
    result = run(source)
    if result != expected or source != original:
        raise AssertionError(f"{name}: result mismatch or input mutation")
    for before, after in zip(source["sections"], result["sections"], strict=True):
        for block, updated in zip(before["blocks"], after["blocks"], strict=True):
            if block["metadata"] is not updated["metadata"]:
                raise AssertionError(f"{name}: untouched metadata lost sharing")


def run(samples, iterations, prepare_iterations):
    controls = counter_free_shared_plan()
    preparation = []
    hot = []
    for count in (1, 8):
        edits = tuple((op.path[-1].key, op.transform) for op in make_operations(count))
        builders = factories(edits, controls)
        preparation.append({
            "distinct_leaf_paths": count,
            **measure(builders, samples, prepare_iterations),
        })
        programs = {name: build() for name, build in builders.items()}

        for sections, blocks in ((1, 1), (8, 16), (32, 64)):
            source = make_document(sections, blocks)
            original = make_document(sections, blocks)
            expected, _ = apply_sequential(original, structural_operations(edits))
            for name, program in programs.items():
                verify(program, source, expected, original, name)
            calls = {name: partial(program, source) for name, program in programs.items()}
            timings = measure(calls, samples, iterations)
            if source != original:
                raise AssertionError("timed execution mutated the source")
            hot.append({
                "sections": sections,
                "blocks_per_section": blocks,
                "focuses_per_path": sections * blocks,
                "distinct_leaf_paths": count,
                **timings,
            })

    return {
        "python": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "clock": get_clock_info("perf_counter").implementation,
        "gc_enabled": gc.isenabled(),
        "parameters": {
            "samples": samples,
            "hot_iterations_per_sample": iterations,
            "prepare_iterations_per_sample": prepare_iterations,
            "warmup_calls_per_lane_per_phase": 2,
        },
        "method": {
            "unit": "microseconds per complete call; each sample is the batch mean; summary is the median of samples",
            "order": "rotate starting lane by one each round; collect garbage before each timed batch; one process",
            "prepare": "start with leaf keys and the same callback objects; build fresh optics, paths, plans and callback bindings as applicable; discard result each iteration",
            "hot": "reuse one prepared callable per lane across all source sizes; invoke repeatedly on the original source and discard the result",
            "lenspy_updates": "compose the common optic prefix once per construction, prepare one fast Update per sibling and reuse those Update objects in declaration order",
            "st1": "unmodified SharedPlan.execute includes Stats; *_no_counters are diagnostic controls with counter increments removed",
            "handwritten": "static one- and eight-field implementations, valid known shape, every target changes, pure focus-major callbacks; preparation binds callbacks only",
            "fixture": "ST-1 document and suffix functions; all distinct string leaves change; compare to stage-sequential reference, verify untouched metadata identity and source preservation outside timing",
        },
        "preparation": preparation,
        "hot": hot,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=9)
    parser.add_argument("--iterations", type=int, default=10)
    parser.add_argument("--prepare-iterations", type=int, default=30)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.samples, args.iterations, args.prepare_iterations) < 1:
        parser.error("samples and iteration counts must be positive")
    report = run(args.samples, args.iterations, args.prepare_iterations)
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
