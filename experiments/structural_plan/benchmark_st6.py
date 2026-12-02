"""Compare backend-parametric prepared binders with ordinary LensPy Updates."""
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
from benchmark_st3 import load_catalog, make_optics
from lenspy import Update
from st5 import prepare_optic as prepare_st5
from st6 import PreparedOptic, prepare_optic as prepare_st6


def bind_lenspy(optics, callbacks, backend):
    updates = tuple(
        optic.modify(callback, backend=backend)
        for optic, callback in zip(optics, callbacks, strict=True)
    )
    result = updates[0]
    for update in updates[1:]:
        result = result.then(update)
    return result


def bind_prepared(prepared: tuple[PreparedOptic, ...], callbacks):
    updates = tuple(
        optic.bind(callback)
        for optic, callback in zip(prepared, callbacks, strict=True)
    )
    result = updates[0]
    for update in updates[1:]:
        result = result.then(update)
    return result


def build_lenspy(backend):
    optics = make_optics()
    return partial(bind_lenspy, optics, backend=backend)


def build_st5():
    prepared = tuple(
        prepare_st5(optic, assume_pure_recipe=True) for optic in make_optics()
    )
    return partial(bind_prepared, prepared)


def build_st6(backend):
    prepared = tuple(
        prepare_st6(optic, backend=backend, assume_pure_recipe=True)
        for optic in make_optics()
    )
    return partial(bind_prepared, prepared)


def time_call(function, iterations: int) -> float:
    start = perf_counter_ns()
    for _ in range(iterations):
        function()
    return (perf_counter_ns() - start) / iterations / 1000


def session(build, profiles, uses, document):
    bind = build()
    for profile in profiles:
        update = bind(profile)
        for _ in range(uses):
            update(document)


def verify(document, profiles, optics, binders):
    from copy import deepcopy

    original = deepcopy(document)
    for profile in profiles:
        for backend in ("fast", "reference"):
            expected = bind_lenspy(optics, profile, backend)(document)
            for name, bind in binders.items():
                if name.endswith("_reference") != (backend == "reference"):
                    continue
                update = bind(profile)
                if not isinstance(update, Update):
                    raise AssertionError(f"{name}: expected real Update")
                result = update(document)
                if result != expected or document != original or result is document:
                    raise AssertionError(f"{name}: output or source mismatch")
    return True


BUILDERS = {
    "lenspy_fast": partial(build_lenspy, "fast"),
    "lenspy_reference": partial(build_lenspy, "reference"),
    "st5_fast": build_st5,
    "st6_fast": partial(build_st6, "fast"),
    "st6_reference": partial(build_st6, "reference"),
}


def run(samples, iterations, prepare_iterations, batch_iterations):
    documents, profiles, fixture = load_catalog()
    optics = make_optics()
    preparation = {
        "three_public_optics": measure(
            {"make_optics": make_optics}, samples, prepare_iterations
        ),
        "binder_preparation_from_retained_optics": measure(
            {
                "st5_fast": lambda: tuple(
                    prepare_st5(optic, assume_pure_recipe=True) for optic in optics
                ),
                "st6_fast": lambda: tuple(
                    prepare_st6(optic, backend="fast", assume_pure_recipe=True)
                    for optic in optics
                ),
                "st6_reference": lambda: tuple(
                    prepare_st6(optic, backend="reference", assume_pure_recipe=True)
                    for optic in optics
                ),
            },
            samples,
            prepare_iterations,
        ),
    }

    binders = {
        "lenspy_fast": partial(bind_lenspy, optics, backend="fast"),
        "lenspy_reference": partial(bind_lenspy, optics, backend="reference"),
        "st5_fast": partial(
            bind_prepared,
            tuple(prepare_st5(optic, assume_pure_recipe=True) for optic in optics),
        ),
        "st6_fast": partial(
            bind_prepared,
            tuple(
                prepare_st6(optic, backend="fast", assume_pure_recipe=True)
                for optic in optics
            ),
        ),
        "st6_reference": partial(
            bind_prepared,
            tuple(
                prepare_st6(optic, backend="reference", assume_pure_recipe=True)
                for optic in optics
            ),
        ),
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
        verify(document, profiles, optics, binders)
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
            "st5": "previous fast-only Binder implementation",
            "st6": "Binder algebra delegates each primitive to FastP or FunctionP, preserving backend semantics",
            "reference": "ordinary reference Update is the differential oracle for prepared reference binder",
            "sessions": "construct optics and prepared binder, bind each callback profile, then execute on the same original document",
            "fixture": "same uv.lock catalog and sparse synthetic callback profiles as ST-3/ST-5",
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
