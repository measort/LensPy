"""Measure Description cache placement on identical retained display trees."""

import argparse
import gc
import json
import platform
import statistics
import sys
import tracemalloc
from pathlib import Path
from time import perf_counter_ns

from st4_description import POLICIES, _render_known_tree, build


def per_call(call, count):
    start = perf_counter_ns()
    for _ in range(count):
        call()
    return (perf_counter_ns() - start) / count


def sample(policy, depth, count):
    """Cold roots are prepared outside the first-read timer; no result subtraction."""
    _render_known_tree.cache_clear()
    # Retain all owners until the timer stops, so cold construction does not
    # include destruction of an immediately discarded tree.
    start = perf_counter_ns()
    owners = [build(policy, depth) for _ in range(count)]
    construction = (perf_counter_ns() - start) / count
    start = perf_counter_ns()
    for owner in owners:
        owner.render()
    first = (perf_counter_ns() - start) / count
    owner = owners[-1]
    row = {"construct": construction, "first_default": first}
    for repeat in (1, 9, 990):
        # Batches spanning the 2nd, 3rd–11th and 12th–1001st calls on one root.
        row[f"warm_batch_{repeat}"] = per_call(owner.render, repeat)
    for limit in (8, 16, 32):
        # This path intentionally reads Description itself, as a direct caller
        # specifying a limit would. An owner-level cache cannot accelerate it.
        row[f"direct_limit_{limit}"] = per_call(
            lambda: owner._description.render(limit), max(count, 50)
        )
    row["compose_after_render"] = per_call(
        lambda: owner._description.then(owner._description), count
    )
    for reads in (1, 2, 10, 1000):

        def session():
            root = build(policy, depth)
            for _ in range(reads):
                root.render()

        row[f"construct_and_{reads}_reads"] = per_call(session, max(1, count // reads))
    return row


def memory(policy, depth, count):
    """Separate retained owner/tree storage, cached strings and post-release data."""
    _render_known_tree.cache_clear()
    gc.collect()
    tracemalloc.start()
    try:
        owners = [build(policy, depth) for _ in range(count)]
        gc.collect()
        built, build_peak = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        for owner in owners:
            owner.render()
        del owner
        gc.collect()
        warm, warm_peak = tracemalloc.get_traced_memory()
        owner_size = sys.getsizeof(owners[0])
        node_size = sys.getsizeof(owners[0]._description)
        del owners
        gc.collect()
        dropped = tracemalloc.get_traced_memory()[0]
        cached = _render_known_tree.cache_info().currsize
        _render_known_tree.cache_clear()
        gc.collect()
        cleared = tracemalloc.get_traced_memory()[0]
    finally:
        tracemalloc.stop()
    return {
        "policy": policy,
        "depth": depth,
        "retained_owners": count,
        "allocated_nodes_per_tree": 2 * depth - 1,
        "node_shallow_bytes": node_size,
        "owner_shallow_bytes": owner_size,
        "built_bytes": built,
        "build_peak_bytes": build_peak,
        "warmed_bytes": warm,
        "warm_minus_built_bytes": warm - built,
        "warm_peak_bytes": warm_peak,
        "after_drop_bytes": dropped,
        "lru_entries_after_drop": cached,
        "after_cache_clear_bytes": cleared,
    }


def run(samples, count, quick):
    timing = []
    depths = (1, 8) if quick else (1, 8, 32, 128)
    for depth in depths:
        reference = build("uncached", depth).render()
        raw = {policy: {} for policy in POLICIES}
        for round_index in range(samples):
            offset = round_index % len(POLICIES)
            for policy in POLICIES[offset:] + POLICIES[:offset]:
                if build(policy, depth).render() != reference:
                    raise AssertionError((policy, depth))
                gc.collect()
                row = sample(policy, depth, count)
                for phase, value in row.items():
                    raw[policy].setdefault(phase, []).append(value)
        medians = {
            policy: {key: statistics.median(values) for key, values in phases.items()}
            for policy, phases in raw.items()
        }
        timing.append({"depth": depth, "samples_ns": raw, "median_ns": medians})
    memory_cases = ((8, 100),) if quick else ((8, 100), (8, 1000), (1, 10000))
    memory_rows = [
        memory(policy, depth, n) for depth, n in memory_cases for policy in POLICIES
    ]
    return {
        "python": sys.version,
        "platform": platform.platform(),
        "implementation": platform.python_implementation(),
        "gil_enabled": sys._is_gil_enabled()
        if hasattr(sys, "_is_gil_enabled")
        else None,
        "samples": samples,
        "owners_per_cold_sample": count,
        "quick": quick,
        "method": {
            "fixture": "Left-associated tree of existing exact string labels, one retained owner per tree. Timings isolate display; recipes, optics and callbacks are excluded.",
            "owners": "All lanes keep a display-only holder. Optic-local calls the actual #10 _Writable._render_description method and adds its cache slot. Other owners have one reference.",
            "alternatives": "Uncached uses shipping Description. Node caches trusted default renders lazily. Eager fully renders each node when made. LRU admits only synthetic immutable trees and strongly retains up to 128 tree roots.",
            "timing": "ns per operation/session. Per-round lane rotation. First read across distinct owners. Warm batches reuse the last owner. Explicit limits use direct Description.render, even in optic-local and external LRU lanes.",
            "memory": "Bytes traced in a new tracemalloc session per case; plain labels are preallocated and shared. Built and warm include the owner list. After drop counts retained tree storage (LRU); small residuals include probe integers. Shallow sizes model only display fields.",
        },
        "timing": timing,
        "memory": memory_rows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=7)
    parser.add_argument("--iterations", type=int, default=24)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.samples, args.iterations) < 1:
        parser.error("--samples and --iterations must be positive")
    report = json.dumps(run(args.samples, args.iterations, args.quick), indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(report)


if __name__ == "__main__":
    main()
