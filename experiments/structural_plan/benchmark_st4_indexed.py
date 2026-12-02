"""Measure the indexed Binder against the two FastP display paths and ST-3."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import platform
import statistics
import sys
import tracemalloc
from collections.abc import Callable
from functools import partial
from pathlib import Path
from time import get_clock_info, perf_counter_ns
from typing import cast

from benchmark_st2 import measure
from benchmark_st3 import bind_handwritten, load_catalog, make_optics, session, verify
from lenspy import Update, _engine
from lenspy._display import callable_name
from lenspy.optics import S, T, _Writable
from st3 import prepare_family
from st4_binder import prepare_binder, trusted_each_list, trusted_item


def modify_uncached(self, operation, /, *, backend="fast"):
    """PR #9 _Writable.modify body, including its runtime typing.cast."""
    run = _engine.prepare_update(self._recipe, operation, backend)
    return Update(
        cast(Callable[[S], T], run),
        f"{self._description.render()}, modify={callable_name(operation)}",
        backend,
    )


def trusted_optics():
    prefix = (
        trusted_item("package", list[dict])
        >> trusted_each_list(dict)
        >> trusted_item("wheels", list[dict])
        >> trusted_each_list(dict)
    )
    return (
        prefix >> trusted_item("url", str),
        prefix >> trusted_item("hash", str),
        prefix >> trusted_item("size", int),
    )


def bind_fast(optics, modify, callbacks):
    first, second, third = (
        modify(optic, callback, backend="fast")
        for optic, callback in zip(optics, callbacks, strict=True)
    )
    return first.then(second).then(third)


def bind_indexed(prepared, callbacks):
    first, second, third = (
        optic.bind(callback)
        for optic, callback in zip(prepared, callbacks, strict=True)
    )
    return first.then(second).then(third)


def prepare_indexed(optics):
    return partial(bind_indexed, tuple(prepare_binder(optic) for optic in optics))


def raw_runner_cost(profile, samples, iterations):
    """Match the tuple/loop overhead and remove display, Update and .then costs."""
    delegate = _engine.FastP()
    optics = trusted_optics()
    recipes = tuple(optic.optic._recipe for optic in optics)
    runners = tuple(prepare_binder(optic).runner for optic in optics)

    def ordinary():
        return tuple(
            recipe(delegate, cb) for recipe, cb in zip(recipes, profile, strict=True)
        )

    def indexed():
        return tuple(runner(cb) for runner, cb in zip(runners, profile, strict=True))

    return measure(
        {"recipe_on_retained_fastp": ordinary, "indexed_runner": indexed},
        samples,
        iterations,
    )


# Each pair supplies (fresh optic construction, preparation for profile binding).
# FastP has no structural preparation: the partial only holds the existing optics.
LANES = {
    "lenspy": (make_optics, lambda optics: partial(bind_fast, optics, modify_uncached)),
    "lenspy_cached_description": (
        make_optics,
        lambda optics: partial(bind_fast, optics, _Writable.modify),
    ),
    "indexed_binder": (trusted_optics, prepare_indexed),
    "st3_closure": (
        make_optics,
        lambda optics: prepare_family(optics, specialize=False).bind,
    ),
    "st3_specialized": (
        make_optics,
        lambda optics: prepare_family(optics, specialize=True).bind,
    ),
}


def build(construct, prepare):
    return prepare(construct())


def independent_first(cases, samples, iterations):
    """One call per fresh input; construct independently outside the timed loop."""
    raw = {name: [] for name in cases}
    names = tuple(cases)
    for make_input, run in cases.values():
        for _ in range(2):
            run(make_input())
    for index in range(samples):
        offset = index % len(names)
        for name in names[offset:] + names[:offset]:
            make_input, run = cases[name]
            inputs = [make_input() for _ in range(iterations)]
            gc.collect()
            start = perf_counter_ns()
            for one in inputs:
                run(one)
            raw[name].append((perf_counter_ns() - start) / iterations / 1000)
            del inputs, one
    return {
        "samples_us": raw,
        "median_us": {name: statistics.median(row) for name, row in raw.items()},
    }


def allocation_sample(make, count):
    # Preallocate the outer holders; their bytes are outside the probe.
    keep = [None] * count
    gc.collect()
    tracemalloc.start()
    try:
        for index in range(count):
            keep[index] = make()
        gc.collect()
        retained, peak = tracemalloc.get_traced_memory()
        return {"retained_bytes": retained, "peak_bytes": peak}
    finally:
        tracemalloc.stop()


def memory(builders, profiles, trials, count):
    def retain_profiles(construct):
        bind = construct()
        return bind, tuple(bind(profile) for profile in profiles)

    rows = {}
    for name, construct in builders.items():
        rows[name] = {
            phase: [allocation_sample(make, count) for _ in range(trials)]
            for phase, make in (
                ("new_family", construct),
                ("new_family_and_four_updates", partial(retain_profiles, construct)),
            )
        }
    return rows


def run(samples, iterations, prepare_iterations, batch_iterations, memory_count):
    documents, profiles, fixture = load_catalog()
    builders = {name: partial(build, *pair) for name, pair in LANES.items()}
    builders["handwritten"] = lambda: bind_handwritten
    binders = {name: construct() for name, construct in builders.items()}
    for profile in profiles:
        display = repr(binders["lenspy"](profile))
        for name, bind in binders.items():
            update = bind(profile)
            if name != "handwritten" and (
                not isinstance(update, Update) or repr(update) != display
            ):
                raise AssertionError(f"{name}: Update type or display mismatch")

    phase = {
        "bind_raw_runners_only": raw_runner_cost(
            profiles[0], samples, prepare_iterations
        ),
        "construct_three_optics": measure(
            {"public": make_optics, "with_trust_handles": trusted_optics},
            samples,
            prepare_iterations,
        ),
        "prepare_from_independent_cold_optics": independent_first(
            LANES, samples, prepare_iterations
        ),
        "first_bind_from_independent_preparation": independent_first(
            {
                name: (construct, lambda bind: bind(profiles[0]))
                for name, construct in builders.items()
            },
            samples,
            prepare_iterations,
        ),
        "warm_bind_from_retained_preparation": measure(
            {name: partial(bind, profiles[0]) for name, bind in binders.items()},
            samples,
            prepare_iterations,
        ),
    }
    hot = {}
    sessions = []
    for case, document in documents.items():
        fixture[case] = verify(document, profiles, binders)
        hot[case] = measure(
            {
                name: partial(bind(profiles[0]), document)
                for name, bind in binders.items()
            },
            samples,
            iterations,
        )
        for profile_count, uses in ((1, 1), (4, 1), (1, 8), (4, 8)):
            calls = {
                name: partial(
                    session, construct, profiles[:profile_count], uses, document
                )
                for name, construct in builders.items()
            }
            times = measure(calls, samples, batch_iterations)
            sessions.append(
                {
                    "case": case,
                    "profiles": profile_count,
                    "uses_per_profile": uses,
                    **times,
                    "median_us_per_execution": {
                        name: total / (profile_count * uses)
                        for name, total in times["median_us"].items()
                    },
                }
            )
    return {
        "python": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "clock": get_clock_info("perf_counter").implementation,
        "gc_enabled": gc.isenabled(),
        "source_sha256_lf": {
            name: hashlib.sha256(
                Path(__file__).with_name(name).read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
            for name in ("benchmark_st4_indexed.py", "st4_binder.py", "st3.py")
        },
        "parameters": {
            "samples": samples,
            "hot_iterations": iterations,
            "prepare_iterations": prepare_iterations,
            "session_iterations": batch_iterations,
            "memory_count": memory_count,
            "memory_trials": 3,
        },
        "method": {
            "timing": "Microseconds per operation. Two warmups; rotate lane order; full GC before each batch. Record batch means and median across rounds.",
            "lenspy": "Reproduces PR #9 _Writable.modify body including the typing.cast, using this checkout's optic layout. Both FastP controls use the same calling convention and three-stage chain.",
            "lenspy_cached_description": "Actual _Writable.modify on this checkout. Cold bind and fresh sessions include the first render; warm binds reuse the optic-local default display cache.",
            "indexed_binder": "Fresh sessions construct the public optics and their experimental trusted handles, then prepare three binders and bind three real Updates. Profiles retain independent callbacks.",
            "st3": "Actual closure and specialized families on the same three known public built-ins. Specialized preparation includes compilation.",
            "handwritten": "Fixed three-pass Python source. Constructing optics or preparing a family is inapplicable. Binding creates a closure; there is no Update display or protocol.",
            "phases": "Prepare from a new independently constructed optic family per iteration (FastP sets up only a benchmark partial). First bind gets a separate newly prepared binder per iteration. Prepared or bound return values are discarded at loop iteration end.",
            "raw_runners": "Three direct recipe(FastP, callback) calls on one retained stateless delegate vs three prepared.runner(callback) calls. This diagnostic excludes FastP selection, callable validation, display, typing.cast, Update construction and chaining.",
            "hot_sessions": "One-wheel and full original lockfile inputs; prebound hot calls exclude source allocation and binding. Each session starts from the declarations and includes fresh construction, optional preparation, distinct bindings and all calls. Parsing and callback construction excluded throughout.",
            "memory": "Independent tracemalloc trials after timing. Keep N fresh binders, or N binders plus four updates each (shared preexisting callbacks). Drop temporary objects; read retained bytes after GC and peak since trace start. Outer holder slots preallocated. Python allocations only; no RSS or code resident before tracing.",
        },
        "fixture": fixture,
        "preparation": phase,
        "hot": hot,
        "sessions": sessions,
        "memory": memory(builders, profiles, 3, memory_count),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--iterations", type=int, default=12)
    parser.add_argument("--prepare-iterations", type=int, default=30)
    parser.add_argument("--batch-iterations", type=int, default=3)
    parser.add_argument("--memory-count", type=int, default=32)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    counts = (
        args.samples,
        args.iterations,
        args.prepare_iterations,
        args.batch_iterations,
        args.memory_count,
    )
    if min(counts) < 1:
        parser.error("all sample, iteration and memory counts must be positive")
    payload = json.dumps(run(*counts), indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")
