"""Measure lazy optic-description caching without changing Update execution."""
from __future__ import annotations

import argparse
import gc
import json
import platform
import statistics
import sys
import tracemalloc
from functools import partial
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from lenspy import item
from lenspy import _engine
from lenspy._display import callable_name
from lenspy.operations import Update


def make_optic(depth: int = 3, salt: int = 0):
    optic = item(f"root_{salt}", dict)
    for index in range(depth - 1):
        optic = optic >> item(f"field_{index}", dict)
    return optic


def identity(value):
    return value


def baseline_bind(optic, callback=identity):
    """The pre-ST-4 _Writable.modify implementation, reproduced verbatim."""
    run = _engine.prepare_update(optic._recipe, callback, "fast")
    return Update(
        run,
        f"{optic._description.render()}, modify={callable_name(callback)}",
        "fast",
    )


def candidate_bind(optic, callback=identity):
    return optic.modify(callback, backend="fast")


def time_call(function, iterations: int) -> float:
    start = perf_counter_ns()
    for _ in range(iterations):
        function()
    return (perf_counter_ns() - start) / iterations / 1000


def measure(calls, samples: int, iterations: int):
    for call in calls.values():
        call()
        call()
    raw = {name: [] for name in calls}
    names = tuple(calls)
    for sample in range(samples):
        offset = sample % len(names)
        order = names[offset:] + names[:offset]
        for name in order:
            gc.collect()
            raw[name].append(time_call(calls[name], iterations))
    return {
        "samples_us": raw,
        "median_us": {name: statistics.median(values) for name, values in raw.items()},
    }


def build_deep_document(depth: int):
    result = {"value": 1}
    for index in reversed(range(depth - 1)):
        result = {f"field_{index}": result}
    return {"root_0": result}


def measure_first_bind(depth: int, samples: int, iterations: int):
    """Time the first bind on already-constructed, still-cold optics."""
    raw = {"baseline": [], "candidate": []}
    for sample in range(samples):
        baseline_optics = [make_optic(depth) for _ in range(iterations)]
        candidate_optics = [make_optic(depth) for _ in range(iterations)]
        order = ("baseline", "candidate") if sample % 2 == 0 else ("candidate", "baseline")
        for lane in order:
            optics = baseline_optics if lane == "baseline" else candidate_optics
            binder = baseline_bind if lane == "baseline" else candidate_bind
            gc.collect()
            start = perf_counter_ns()
            for optic in optics:
                binder(optic)
            raw[lane].append((perf_counter_ns() - start) / iterations / 1000)
    return {
        "samples_us": raw,
        "median_us": {name: statistics.median(values) for name, values in raw.items()},
    }


def memory_probe(count: int, depth: int):
    gc.collect()
    tracemalloc.start()
    optics = [make_optic(depth, salt=index) for index in range(count)]
    gc.collect()
    before_current, before_peak = tracemalloc.get_traced_memory()
    for optic in optics:
        optic.modify(identity)
    gc.collect()
    after_current, after_peak = tracemalloc.get_traced_memory()
    cached = sum(optic._rendered_description is not None for optic in optics)
    optic_size = sys.getsizeof(optics[0]) if optics else 0
    tracemalloc.stop()
    return {
        "optic_count": count,
        "depth": depth,
        "cached_count": cached,
        "retained_delta_bytes": after_current - before_current,
        "peak_delta_bytes": after_peak - before_peak,
        "optic_shallow_size_bytes": optic_size,
    }


def run(samples: int, iterations: int, memory_count: int):
    rows = []
    for depth in (1, 3, 8, 16, 24):
        optic = make_optic(depth)
        description = optic._description
        callbacks = {
            "baseline_render_each_bind": partial(baseline_bind, optic),
            "optic_cached_bind": partial(candidate_bind, optic),
        }
        # Prime only the candidate cache; baseline continues to render every time.
        candidate_bind(optic)
        bind = measure(callbacks, samples, iterations)

        first_bind = measure_first_bind(depth, samples, iterations)
        cold = measure(
            {
                "baseline_fresh_optic": lambda: baseline_bind(make_optic(depth)),
                "candidate_fresh_optic": lambda: candidate_bind(make_optic(depth)),
            },
            samples,
            iterations,
        )
        prefix = optic._description.render()
        callback_label = callable_name(identity)
        phases = measure(
            {
                "description_render": lambda: optic._description.render(),
                "recipe_prepare": lambda: _engine.prepare_update(optic._recipe, identity, "fast"),
                "callable_name": lambda: callable_name(identity),
                "update_construction": lambda: Update(lambda source: source, f"{prefix}, modify={callback_label}", "fast"),
            },
            samples,
            iterations,
        )

        update = candidate_bind(optic)
        hot = measure(
            {"prebound_update": lambda: update(build_deep_document(depth))},
            samples,
            iterations,
        )
        expected = update(build_deep_document(depth))
        if expected != build_deep_document(depth):
            raise AssertionError("identity callback changed the fixture")
        if optic._rendered_description != description.render():
            raise AssertionError("cached description differs from canonical rendering")
        rows.append(
            {
                "depth": depth,
                "description_chars": len(description.render()),
                "bind": bind,
                "first_bind_existing_cold_optic": first_bind,
                "cold_construct_and_bind": cold,
                "preparation_phases": phases,
                "prebound_hot": hot,
            }
        )

    return {
        "python": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "parameters": {
            "samples": samples,
            "iterations_per_sample": iterations,
            "memory_optics": memory_count,
        },
        "method": {
            "baseline": "reproduces pre-ST-4 _Writable.modify: prepare_update + Description.render + callable_name + Update construction",
            "candidate": "current optic.modify with lazy per-optic rendered-description cache",
            "bind": "retained optic, callback binding repeated; candidate cache is primed before timing",
            "cold": "construct a fresh optic and bind once; no cache reuse is possible",
            "hot": "one already-bound Update applied repeatedly; this phase should not depend on description rendering",
            "memory": "tracemalloc retained and peak deltas after rendering descriptions on N retained optics; excludes process baseline",
        },
        "cases": rows,
        "memory": memory_probe(memory_count, 8),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=9)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--memory-optics", type=int, default=5000)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.samples, args.iterations, args.memory_optics) < 1:
        parser.error("sample and iteration counts must be positive")
    report = run(args.samples, args.iterations, args.memory_optics)
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
