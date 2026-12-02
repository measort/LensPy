"""Compare callback-independent Profunctor binders with existing LensPy updates."""
from __future__ import annotations

import argparse
import json
import platform
import statistics
import sys
from functools import partial
from pathlib import Path
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from benchmark_st2 import measure
from benchmark_st3 import (
    bind_handwritten,
    bind_lenspy,
    load_catalog,
    make_optics,
)
from lenspy import Update
from st3 import prepare_family
from st5 import PreparedOptic, prepare_optic


def bind_prepared(prepared: tuple[PreparedOptic, ...], callbacks):
    updates = tuple(
        optic.bind(callback)
        for optic, callback in zip(prepared, callbacks, strict=True)
    )
    if not updates:
        raise ValueError("at least one prepared optic is required")
    result = updates[0]
    for update in updates[1:]:
        result = result.then(update)
    return result


def build_lenspy():
    optics = make_optics()
    return partial(bind_lenspy, optics)


def build_st5():
    prepared = tuple(
        prepare_optic(optic, assume_pure_recipe=True)
        for optic in make_optics()
    )
    return partial(bind_prepared, prepared)


def build_st3_closure():
    return prepare_family(make_optics(), specialize=False).bind


def build_st3_specialized():
    return prepare_family(make_optics(), specialize=True).bind


def build_handwritten():
    return bind_handwritten


BUILDERS = {
    "lenspy": build_lenspy,
    "st5_prepared_recipe": build_st5,
    "st3_closure": build_st3_closure,
    "st3_specialized": build_st3_specialized,
    "handwritten": build_handwritten,
}


def time_call(function, iterations: int) -> float:
    start = perf_counter_ns()
    for _ in range(iterations):
        function()
    return (perf_counter_ns() - start) / iterations / 1000


def verify(document, profiles, binders):
    from copy import deepcopy

    original = deepcopy(document)
    ordinary = binders["lenspy"](profiles[0])
    expected = ordinary(document)
    for profile in profiles:
        for name, bind in binders.items():
            update = bind(profile)
            if not isinstance(update, Update) and name != "handwritten":
                raise AssertionError(f"{name}: expected a real LensPy Update")
            result = update(document)
            if result != (expected if profile is profiles[0] else binders["lenspy"](profile)(document)):
                raise AssertionError(f"{name}: value mismatch")
            if document != original or result is document:
                raise AssertionError(f"{name}: source/root identity mismatch")
    return True


def session(build, profiles, uses, document):
    bind = build()
    for profile in profiles:
        update = bind(profile)
        for _ in range(uses):
            update(document)


def run(samples, iterations, prepare_iterations, batch_iterations):
    documents, profiles, fixture = load_catalog()
    optics = make_optics()
    preparation = {
        "three_public_optics": measure(
            {"make_optics": make_optics}, samples, prepare_iterations
        ),
        "prepared_binder_from_retained_optics": measure(
            {
                "st5": lambda: tuple(
                    prepare_optic(optic, assume_pure_recipe=True) for optic in optics
                ),
                "st3_closure": lambda: prepare_family(optics, specialize=False),
                "st3_specialized": lambda: prepare_family(optics, specialize=True),
            },
            samples,
            prepare_iterations,
        ),
    }

    prepared = tuple(
        prepare_optic(optic, assume_pure_recipe=True) for optic in optics
    )
    closure = prepare_family(optics, specialize=False)
    specialized = prepare_family(optics, specialize=True)
    binders = {
        "lenspy": partial(bind_lenspy, optics),
        "st5_prepared_recipe": partial(bind_prepared, prepared),
        "st3_closure": closure.bind,
        "st3_specialized": specialized.bind,
        "handwritten": bind_handwritten,
    }
    preparation["bind_one_profile_from_retained_preparation"] = measure(
        {
            name: partial(bind, profiles[0])
            for name, bind in binders.items()
        },
        samples,
        prepare_iterations,
    )

    hot = {}
    sessions = []
    for case, document in documents.items():
        fixture[case] = {
            "packages": len(document["package"]),
            "wheels": sum(len(package["wheels"]) for package in document["package"]),
            "profiles": len(profiles),
        }
        verify(document, profiles, binders)
        hot[case] = measure(
            {
                name: partial(bind(profiles[0]), document)
                for name, bind in binders.items()
            },
            samples,
            iterations,
        )
        for profile_count, uses in ((1, 1), (4, 1), (1, 8), (4, 8)):
            timings = measure(
                {
                    name: partial(session, build, profiles[:profile_count], uses, document)
                    for name, build in BUILDERS.items()
                },
                samples,
                batch_iterations,
            )
            sessions.append(
                {
                    "case": case,
                    "profiles": profile_count,
                    "uses_per_profile": uses,
                    **timings,
                    "median_us_per_execution": {
                        name: latency / (profile_count * uses)
                        for name, latency in timings["median_us"].items()
                    },
                }
            )

    return {
        "python": sys.version,
        "implementation": platform.python_implementation(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "parameters": {
            "samples": samples,
            "hot_iterations_per_sample": iterations,
            "prepare_iterations_per_sample": prepare_iterations,
            "session_iterations_per_sample": batch_iterations,
            "warmup_calls_per_lane": 2,
        },
        "method": {
            "lenspy": "retained public optics; each bind calls the current fast .modify and chains real Updates",
            "st5": "interpret each optic recipe once into a callback -> runner binder; each bind creates a real Update",
            "st3": "existing closure and generated-walker families",
            "handwritten": "the ST-3 fixed three-stage loop",
            "sessions": "construct each runner, bind each distinct profile once, execute it the requested number of times against the same original document",
            "fixture": "same uv.lock catalog and sparse synthetic callbacks as ST-3; callback objects and fixture creation are outside timers",
        },
        "fixture": fixture,
        "preparation": preparation,
        "hot": hot,
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--samples", type=int, default=8)
    parser.add_argument("--iterations", type=int, default=12)
    parser.add_argument("--prepare-iterations", type=int, default=30)
    parser.add_argument("--batch-iterations", type=int, default=3)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.samples, args.iterations, args.prepare_iterations, args.batch_iterations) < 1:
        parser.error("sample and iteration counts must be positive")
    report = run(args.samples, args.iterations, args.prepare_iterations, args.batch_iterations)
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
