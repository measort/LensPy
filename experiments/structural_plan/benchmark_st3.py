"""Measure reuse of structural preparation on LensPy's wheel catalog."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
import sys
import tomllib
from copy import deepcopy
from dataclasses import dataclass, replace
from functools import partial
from pathlib import Path
from time import get_clock_info

from benchmark_st2 import measure
from lenspy import each_list, item
from lenspy._engine import plain_dict, plain_list
from st3 import prepare_family

ROOT = Path(__file__).resolve().parents[2]
KEYS = ("url", "hash", "size")


def make_optics():
    prefix = (
        item("package", list[dict])
        >> each_list(dict)
        >> item("wheels", list[dict])
        >> each_list(dict)
    )
    return (
        prefix >> item("url", str),
        prefix >> item("hash", str),
        prefix >> item("size", int),
    )


def bind_lenspy(optics, callbacks):
    first, second, third = (
        optic.modify(callback, backend="fast")
        for optic, callback in zip(optics, callbacks, strict=True)
    )
    return first.then(second).then(third)


@dataclass(frozen=True, slots=True)
class _RenderedDescription:
    text: str

    def render(self):
        return self.text


def cached_description_binder(optics):
    # Only change what .render() does. These optics run the shipping .modify()
    # method, including the type cast, fast recipe preparation and Update repr.
    cached = tuple(
        replace(optic, _description=_RenderedDescription(optic._description.render()))
        for optic in optics
    )
    return partial(bind_lenspy, cached)


def edit_column(source, key, callback):
    """Handwritten, operation-major walk with the fast backend's copy timing."""
    packages = plain_list(plain_dict(source)["package"])
    updated_packages = [] if packages else packages
    for package in packages:
        wheels = plain_list(plain_dict(package)["wheels"])
        updated_wheels = [] if wheels else wheels
        for wheel in wheels:
            value = callback(plain_dict(wheel)[key])
            updated = wheel.copy()
            updated[key] = value
            updated_wheels.append(updated)
        updated = package.copy()
        updated["wheels"] = updated_wheels
        updated_packages.append(updated)
    updated = source.copy()
    updated["package"] = updated_packages
    return updated


def bind_handwritten(callbacks):
    url, digest, size = callbacks

    def update(source):
        source = edit_column(source, "url", url)
        source = edit_column(source, "hash", digest)
        return edit_column(source, "size", size)

    return update


def constructors():
    # Every call starts from the same three field declarations. Handwritten
    # code already contains those paths; there is no optic to construct.
    return {
        "lenspy": lambda: partial(bind_lenspy, make_optics()),
        "closure": lambda: prepare_family(make_optics(), specialize=False).bind,
        "specialized": lambda: prepare_family(make_optics(), specialize=True).bind,
        "handwritten": lambda: bind_handwritten,
    }


def replacement(mapping):
    def apply(value):
        return mapping.get(value, value)

    return apply


def load_catalog():
    lock = (ROOT / "uv.lock").read_bytes()
    catalog = tomllib.loads(lock.decode("utf-8"))
    missing_wheels = []
    for package in catalog["package"]:
        if "wheels" not in package:
            missing_wheels.append(package["name"])
            package["wheels"] = []
    wheels = [wheel for package in catalog["package"] for wheel in package["wheels"]]

    # Synthetic metadata overrides for a sparse subset of the real records.
    # Construct once; every lane receives the very same callback objects.
    profiles = []
    for offset in range(4):
        selected = wheels[offset::37]
        profiles.append(
            (
                replacement(
                    {
                        w["url"]: w["url"].replace(
                            "files.pythonhosted.org", "mirror.example"
                        )
                        for w in selected
                    }
                ),
                replacement(
                    {
                        w["hash"]: "sha256:" + f"{i + 1:064x}"
                        for i, w in enumerate(selected)
                    }
                ),
                replacement({w["size"]: w["size"] + 1 for w in selected}),
            )
        )
    tiny = {**catalog, "package": [catalog["package"][0]]}
    provenance = {
        "source": "uv.lock",
        "sha256_lf": hashlib.sha256(lock.replace(b"\r\n", b"\n")).hexdigest(),
        "packages_missing_wheels_normalized_to_empty": missing_wheels,
        "selectors": "four override profiles, selected wheel indices offset::37, offsets 0..3",
    }
    return {"first_package": tiny, "full_lock": catalog}, profiles, provenance


def verify(document, profiles, binders):
    original = deepcopy(document)
    wheels = [w for p in document["package"] for w in p["wheels"]]
    changes = []
    for profile in profiles:
        changes.append(
            {
                key: sum(callback(w[key]) is not w[key] for w in wheels)
                for key, callback in zip(KEYS, profile, strict=True)
            }
        )
        ordinary = binders["lenspy"](profile)
        expected = ordinary(document)
        for name, bind in binders.items():
            update = bind(profile)
            if name == "lenspy_cached_description" and repr(update) != repr(ordinary):
                raise AssertionError("description cache altered Update repr")
            result = update(document)
            if result != expected or document != original or result is document:
                raise AssertionError(
                    f"{name}: value, root identity, or source mismatch"
                )
            for before, after in zip(
                document["package"], result["package"], strict=True
            ):
                if before is after or before["source"] is not after["source"]:
                    raise AssertionError(
                        f"{name}: incorrect package or metadata identity"
                    )
                if (before["wheels"] is after["wheels"]) != (not before["wheels"]):
                    raise AssertionError(f"{name}: incorrect wheels list identity")
                if any(
                    a is b
                    for a, b in zip(before["wheels"], after["wheels"], strict=True)
                ):
                    raise AssertionError(f"{name}: expected a fresh wheel dictionary")
    return {
        "packages": len(document["package"]),
        "wheels_per_package": [len(p["wheels"]) for p in document["package"]],
        "wheels": len(wheels),
        "changed_values_per_profile": changes,
    }


def session(build, profiles, uses, document):
    bind = build()
    for profile in profiles:
        update = bind(profile)
        for _ in range(uses):
            update(document)


def run(samples, iterations, prepare_iterations, batch_iterations):
    documents, profiles, fixture = load_catalog()
    builders = constructors()
    binders = {name: build() for name, build in builders.items()}
    optics = make_optics()
    bind_controls = {
        **binders,
        "lenspy_cached_description": cached_description_binder(optics),
    }
    preparation = {
        "optics": measure(
            {"three_public_optics": make_optics}, samples, prepare_iterations
        ),
        "family_from_retained_optics": measure(
            {
                "closure": partial(prepare_family, optics, specialize=False),
                "specialized": partial(prepare_family, optics, specialize=True),
            },
            samples,
            prepare_iterations,
        ),
        "bind_from_retained_structure": measure(
            {name: partial(bind, profiles[0]) for name, bind in bind_controls.items()},
            samples,
            prepare_iterations,
        ),
    }
    hot = {}
    sessions = []
    for case, document in documents.items():
        fixture[case] = verify(document, profiles, bind_controls)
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
                name: partial(session, build, profiles[:profile_count], uses, document)
                for name, build in builders.items()
            }
            timings = measure(calls, samples, batch_iterations)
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
        "clock": get_clock_info("perf_counter").implementation,
        "parameters": {
            "samples": samples,
            "hot_iterations_per_sample": iterations,
            "prepare_iterations_per_sample": prepare_iterations,
            "session_iterations_per_sample": batch_iterations,
            "warmup_calls_per_lane_per_phase": 2,
        },
        "method": {
            "sampling": "microseconds per call (sessions per whole session); means within batches, medians across rounds; rotated lane order; full GC before each batch",
            "preparation": "measure fresh public optic construction, optional family preparation from retained optics, and binding one fresh three-stage update separately; all lanes reuse callback objects",
            "lenspy_cached_description": "binding-only diagnostic: render each retained optic description once before timing; use ordinary .modify(backend='fast') and .then() on copies with identical recipes and cached display text, verifying Update repr and result for each profile",
            "hot": "one prepared update bound to profile 0, called repeatedly on the original document, output discarded",
            "sessions": "construct optics and optional family once where applicable; bind each distinct profile once, apply to original document R times; measured as one timed unit",
            "handwritten": "fixed three-stage traversal of the same built-ins; the same exact-container checks, callback schedule and copy timing; binding creates a closure",
            "fixture": "local lockfile artifact data, synthetic sparse overrides; parsing, normalization, callback creation and correctness checks are outside all timers",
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
    if (
        min(
            args.samples,
            args.iterations,
            args.prepare_iterations,
            args.batch_iterations,
        )
        < 1
    ):
        parser.error("sample and iteration counts must be positive")
    report = run(
        args.samples, args.iterations, args.prepare_iterations, args.batch_iterations
    )
    payload = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8", newline="\n")
    else:
        print(payload, end="")


if __name__ == "__main__":
    main()
