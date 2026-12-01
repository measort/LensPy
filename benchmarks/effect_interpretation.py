"""Same-interpreter release comparison, with a small runner experiment.

Pass named source trees (directories containing lenspy/) rather than importing
different releases into one process. For example, after extracting git archives:

    python benchmarks/effect_interpretation.py --source a4=.../src \
        --source a5=.../src --source a6=src --output verification/a6/benchmark.json

All implementations of a case use the same callback and equal inputs/results.
Handwritten implementations assume the stated input shape; they need not be
general optics. Neither sleep(0) nor the generator probe models real I/O.
"""

from __future__ import annotations

import argparse
import asyncio
import copy
import cProfile
import hashlib
import json
import platform
import pstats
import statistics
import subprocess
import sys
import time
from pathlib import Path


def generated_list(source):
    """Probe: a shared suspend/resume traversal kernel, not a full interpreter."""
    if not source:
        return source
    updated = []
    for value in source:
        updated.append((yield value))
    return updated


def generator_sync(callback):
    def run(source):
        pending = generated_list(source)
        try:
            try:
                value = next(pending)
            except StopIteration as complete:
                return complete.value
            while True:
                replacement = callback(value)
                try:
                    value = pending.send(replacement)
                except StopIteration as complete:
                    return complete.value
        finally:
            pending.close()

    return run


def generator_async(callback):
    async def run(source):
        pending = generated_list(source)
        try:
            try:
                value = next(pending)
            except StopIteration as complete:
                return complete.value
            while True:
                replacement = await callback(value)
                try:
                    value = pending.send(replacement)
                except StopIteration as complete:
                    return complete.value
        finally:
            pending.close()

    return run


def make_cases(lp, size):
    Ok, Err, Valid, Invalid = lp.Ok, lp.Err, lp.Valid, lp.Invalid
    Segment, Failure = lp.Segment, lp.ValidationFailure
    failure = Failure("negative", (Segment("validation", "range"),))

    def bump(value):
        return value + 1

    def result(value):
        return Err(failure) if value < 0 else Ok(bump(value))

    def validated(value):
        return Invalid((failure,)) if value < 0 else Valid(bump(value))

    def async_callback(callback, pause):
        async def run(value):
            if pause:
                await asyncio.sleep(0)
            return callback(value)

        return run

    # Direct helpers for a known tree shape. Reading captures each parent
    # once; unwinding copies it once, without touching unrelated branches.
    def single(callback):
        def run(source):
            value = callback(source["n"])
            candidate = source.copy()
            candidate["n"] = value
            return candidate

        return run

    def single_async(callback):
        async def run(source):
            value = await callback(source["n"])
            candidate = source.copy()
            candidate["n"] = value
            return candidate

        return run

    def deep(callback):
        def run(source):
            outer = source["outer"]
            middle = outer["middle"]
            inner = middle["inner"]
            value = callback(inner["n"])
            return rebuild_deep(source, outer, middle, inner, value)

        return run

    def deep_async(callback):
        async def run(source):
            outer = source["outer"]
            middle = outer["middle"]
            inner = middle["inner"]
            value = await callback(inner["n"])
            return rebuild_deep(source, outer, middle, inner, value)

        return run

    def rebuild_deep(source, outer, middle, inner, value):
        new_inner = inner.copy()
        new_inner["n"] = value
        new_middle = middle.copy()
        new_middle["inner"] = new_inner
        new_outer = outer.copy()
        new_outer["middle"] = new_middle
        candidate = source.copy()
        candidate["outer"] = new_outer
        return candidate

    def index_lens(callback):
        def run(source):
            value = callback(source[1])
            candidate = source.copy()
            candidate[1] = value
            return candidate

        return run

    def index_async(callback):
        async def run(source):
            value = await callback(source[1])
            candidate = source.copy()
            candidate[1] = value
            return candidate

        return run

    def plain_list(callback):
        def run(source):
            return [callback(value) for value in source] if source else source

        return run

    def plain_list_async(callback):
        async def run(source):
            return [await callback(value) for value in source] if source else source

        return run

    def result_list(callback):
        def run(source):
            if not source:
                return Ok(source)
            updated = []
            for index, value in enumerate(source):
                outcome = callback(value)
                if isinstance(outcome, Ok):
                    updated.append(outcome.value)
                else:
                    issue = outcome.error
                    return Err(Failure(issue.message, (Segment("index", index),) + issue.path, issue.code))
            return Ok(updated)

        return run

    def result_list_async(callback):
        async def run(source):
            if not source:
                return Ok(source)
            updated = []
            for index, value in enumerate(source):
                outcome = await callback(value)
                if isinstance(outcome, Ok):
                    updated.append(outcome.value)
                else:
                    issue = outcome.error
                    return Err(Failure(issue.message, (Segment("index", index),) + issue.path, issue.code))
            return Ok(updated)

        return run

    def validation_list(callback, kind="index"):
        def run(source):
            if not source:
                return Valid(source)
            updated, issues = [], []
            for index, value in enumerate(source):
                outcome = callback(value)
                if isinstance(outcome, Valid):
                    updated.append(outcome.value)
                else:
                    prefix = (Segment(kind, index),)
                    for issue in outcome.errors:
                        issues.append(Failure(issue.message, prefix + issue.path, issue.code))
            return Invalid(tuple(issues)) if issues else Valid(updated)

        return run

    def validation_list_async(callback, kind="index"):
        async def run(source):
            if not source:
                return Valid(source)
            updated, issues = [], []
            for index, value in enumerate(source):
                outcome = await callback(value)
                if isinstance(outcome, Valid):
                    updated.append(outcome.value)
                else:
                    prefix = (Segment(kind, index),)
                    for issue in outcome.errors:
                        issues.append(Failure(issue.message, prefix + issue.path, issue.code))
            return Invalid(tuple(issues)) if issues else Valid(updated)

        return run

    def result_single(callback):
        segment = Segment("key", "n")

        def run(source):
            outcome = callback(source["n"])
            if isinstance(outcome, Err):
                issue = outcome.error
                return Err(Failure(issue.message, (segment,) + issue.path, issue.code))
            candidate = source.copy()
            candidate["n"] = outcome.value
            return Ok(candidate)

        return run

    def result_single_async(callback):
        segment = Segment("key", "n")

        async def run(source):
            outcome = await callback(source["n"])
            if isinstance(outcome, Err):
                issue = outcome.error
                return Err(Failure(issue.message, (segment,) + issue.path, issue.code))
            candidate = source.copy()
            candidate["n"] = outcome.value
            return Ok(candidate)

        return run

    def validated_rows(callback):
        key = Segment("key", "n")

        def run(source):
            if not source:
                return Valid(source)
            updated, issues = [], []
            for index, row in enumerate(source):
                outcome = callback(row["n"])
                if isinstance(outcome, Valid):
                    candidate = row.copy()
                    candidate["n"] = outcome.value
                    updated.append(candidate)
                else:
                    prefix = (Segment("index", index), key)
                    for issue in outcome.errors:
                        issues.append(Failure(issue.message, prefix + issue.path, issue.code))
            return Invalid(tuple(issues)) if issues else Valid(updated)

        return run

    def validated_rows_async(callback):
        key = Segment("key", "n")

        async def run(source):
            if not source:
                return Valid(source)
            updated, issues = [], []
            for index, row in enumerate(source):
                outcome = await callback(row["n"])
                if isinstance(outcome, Valid):
                    candidate = row.copy()
                    candidate["n"] = outcome.value
                    updated.append(candidate)
                else:
                    prefix = (Segment("index", index), key)
                    for issue in outcome.errors:
                        issues.append(Failure(issue.message, prefix + issue.path, issue.code))
            return Invalid(tuple(issues)) if issues else Valid(updated)

        return run

    def custom_walk(app, effect, source):
        if not source:
            return app.pure(source)
        chain = app.pure(None)
        for value in source:
            chain = app.lift2(lambda previous, item: (item, previous), chain, effect(value))

        def finish(chain):
            values = []
            while chain is not None:
                item, chain = chain
                values.append(item)
            values.reverse()
            return values

        return app.map(finish, chain)

    numbers = lp.each_list(int)
    scalar = lp.item("n", int)
    nested = lp.item("outer", dict) >> lp.item("middle", dict) >> lp.item("inner", dict) >> scalar
    rows = lp.each_list(dict) >> scalar
    custom = lp.custom_traversal(lambda p, body: p.wander(custom_walk, body), name="cons")
    small = {"n": 3, "keep": []}
    tree = {"outer": {"middle": {"inner": small, "keep": []}, "keep": []}, "keep": []}
    clean = list(range(size))
    early = clean.copy()
    early[1] = -1
    mixed = [-1 if index % 16 == 0 else index for index in clean]
    all_bad = [-1] * size
    dictionary_rows = [{"n": n, "keep": []} for n in mixed]
    cases = {}

    def add(name, source, prepare, handwritten, action, *, asynchronous=False, probe=None):
        factories = {"handwritten": lambda: handwritten(action), "lenspy": lambda: prepare(action)}
        if probe is not None:
            factories["generator_probe"] = lambda: probe(action)
        cases[name] = (source, factories, asynchronous)

    add("sync/item", small, scalar.modify, single, bump)
    add("sync/depth4", tree, nested.modify, deep, bump)
    add("sync/index", [1, 2, 3], lp.at_index(1, int).modify, index_lens, bump)
    add("sync/list", clean, numbers.modify, plain_list, bump, probe=generator_sync)
    add("sync/list_reference", clean, lambda fn: numbers.modify(fn, backend="reference"), plain_list, bump)
    add("sync/result_item", small, scalar.modify_result, result_single, result)
    add("sync/result_list", clean, numbers.modify_result, result_list, result)
    add("sync/result_early", early, numbers.modify_result, result_list, result)
    add("sync/validated_list", clean, numbers.modify_validated, validation_list, validated)
    add("sync/validated_mixed", mixed, numbers.modify_validated, validation_list, validated)
    add("sync/validated_all_errors", all_bad, numbers.modify_validated, validation_list, validated)
    add("sync/validated_rows", dictionary_rows, rows.modify_validated, validated_rows, validated)
    add("sync/validated_wander", mixed, custom.modify_validated, lambda fn: validation_list(fn, "visit"), validated)

    for width in (64, 4096):
        source = dict(enumerate(range(width)))
        keys = tuple(range(0, width, width // 8))
        edits = tuple(lp.edit_with(lp.item(key, int), bump) for key in keys)

        def direct_patch(keys=keys):
            def run(source):
                original = [source[key] for key in keys]
                replacements = {key: bump(value) for key, value in zip(keys, original, strict=True)}
                candidate = source.copy()
                candidate.update(replacements)
                return Valid(candidate)

            return run

        cases[f"sync/patch_{width}_8"] = (source, {
            "handwritten": direct_patch,
            "lenspy": lambda edits=edits: lp.patch(*edits),
        }, False)

        if hasattr(lp, "patch_async"):
            for pause in (False, True):
                prefix = "async/sleep0" if pause else "async/no_sleep"
                change = async_callback(bump, pause)
                async_edits = tuple(lp.edit_with_async(lp.item(key, int), change) for key in keys)

                def direct_async_patch(keys=keys, callback=change):
                    async def run(source):
                        original = [source[key] for key in keys]
                        replacements = {
                            key: await callback(value)
                            for key, value in zip(keys, original, strict=True)
                        }
                        candidate = source.copy()
                        candidate.update(replacements)
                        return Valid(candidate)

                    return run

                cases[f"{prefix}/patch_{width}_8"] = (source, {
                    "handwritten": direct_async_patch,
                    "lenspy": lambda edits=async_edits: lp.patch_async(*edits),
                }, True)

                mixed_edits = tuple(
                    async_edit if index % 2 == 0 else sync_edit
                    for index, (async_edit, sync_edit) in enumerate(zip(async_edits, edits, strict=True))
                )

                def direct_mixed_patch(keys=keys, callback=change):
                    async def run(source):
                        original = [source[key] for key in keys]
                        replacements = {}
                        for index, (key, value) in enumerate(zip(keys, original, strict=True)):
                            replacements[key] = await callback(value) if index % 2 == 0 else bump(value)
                        candidate = source.copy()
                        candidate.update(replacements)
                        return Valid(candidate)

                    return run

                cases[f"{prefix}/patch_mixed_{width}_8"] = (source, {
                    "handwritten": direct_mixed_patch,
                    "lenspy": lambda edits=mixed_edits: lp.patch_async(*edits),
                }, True)

    if hasattr(lp, "patch_async"):
        source = dict(enumerate(range(64)))
        keys = tuple(range(0, 64, 8))
        source[keys[1]] = -1

        async def reject_negative(value):
            if value < 0:
                raise lp.ValidationRejected(failure)
            return bump(value)

        rejected_edits = tuple(lp.edit_with_async(lp.item(key, int), reject_negative) for key in keys)

        def direct_rejected_patch():
            async def run(source):
                original = [source[key] for key in keys]
                replacements = {}
                for key, value in zip(keys, original, strict=True):
                    try:
                        replacements[key] = await reject_negative(value)
                    except lp.ValidationRejected as error:
                        prefix = (Segment("key", key),)
                        return Invalid(tuple(
                            Failure(issue.message, prefix + issue.path, issue.code)
                            for issue in error.failures
                        ))
                candidate = source.copy()
                candidate.update(replacements)
                return Valid(candidate)

            return run

        cases["async/no_sleep/patch_rejected_64_8"] = (source, {
            "handwritten": direct_rejected_patch,
            "lenspy": lambda: lp.patch_async(*rejected_edits),
        }, True)

    for pause in (False, True):
        prefix = "async/sleep0" if pause else "async/no_sleep"
        change, check, validate = (async_callback(fn, pause) for fn in (bump, result, validated))

        def asynchronous(name, source, prepare, handwritten, action, probe=None):
            add(f"{prefix}/{name}", source, prepare, handwritten, action, asynchronous=True, probe=probe)

        asynchronous("item", small, scalar.modify_async, single_async, change)
        asynchronous("depth4", tree, nested.modify_async, deep_async, change)
        asynchronous("index", [1, 2, 3], lp.at_index(1, int).modify_async, index_async, change)
        asynchronous("list", clean, numbers.modify_async, plain_list_async, change, generator_async)
        asynchronous("list_reference", clean, lambda fn: numbers.modify_async(fn, backend="reference"), plain_list_async, change)
        if hasattr(numbers, "modify_result_async"):
            asynchronous("result_item", small, scalar.modify_result_async, result_single_async, check)
            asynchronous("result_list", clean, numbers.modify_result_async, result_list_async, check)
            asynchronous("result_early", early, numbers.modify_result_async, result_list_async, check)
            asynchronous("validated_list", clean, numbers.modify_validated_async, validation_list_async, validate)
            asynchronous("validated_mixed", mixed, numbers.modify_validated_async, validation_list_async, validate)
            asynchronous("validated_all_errors", all_bad, numbers.modify_validated_async, validation_list_async, validate)
            asynchronous("validated_rows", dictionary_rows, rows.modify_validated_async, validated_rows_async, validate)
            asynchronous("validated_wander", mixed, custom.modify_validated_async, lambda fn: validation_list_async(fn, "visit"), validate)
    return cases


def elapsed_sync(fn, count):
    start = time.perf_counter_ns()
    for _ in range(count):
        fn()
    return (time.perf_counter_ns() - start) / 1e9


async def elapsed_async(run, source, count):
    start = time.perf_counter_ns()
    for _ in range(count):
        await run(source)
    return (time.perf_counter_ns() - start) / 1e9


async def measure(source, factories, asynchronous, args):
    original = copy.deepcopy(source)
    operations = {name: factory() for name, factory in factories.items()}

    async def invoke(run):
        return await run(source) if asynchronous else run(source)

    async def execute(run, count):
        if asynchronous:
            return await elapsed_async(run, source, count)
        start = time.perf_counter_ns()
        for _ in range(count):
            run(source)
        return (time.perf_counter_ns() - start) / 1e9

    expected = await invoke(operations["handwritten"])
    for run in operations.values():
        assert await invoke(run) == expected
        assert source == original
        for _ in range(10):
            await invoke(run)

    counts, samples = {}, {"preparation": {}, "execution": {}}
    target = args.target_ms / 1000
    for name, factory in factories.items():
        # Calibrate counts separately so short cases have adequate duration.
        prep_count = max(1, min(500_000, int(target * 100 / max(elapsed_sync(factory, 100), 1e-9))))
        run = operations[name]
        count = max(1, min(500_000, int(target * 10 / max(await execute(run, 10), 1e-9))))
        counts[name] = (prep_count, count)
        samples["preparation"][name] = []
        samples["execution"][name] = []

    names = list(factories)
    for iteration in range(args.samples):
        offset = iteration % len(names)
        for name in names[offset:] + names[:offset]:
            prep_count, count = counts[name]
            samples["preparation"][name].append(elapsed_sync(factories[name], prep_count) * 1e6 / prep_count)
            samples["execution"][name].append(await execute(operations[name], count) * 1e6 / count)
    assert source == original
    return {"iterations": counts, "samples_us": samples}


async def profile_case(source, run, asynchronous):
    profiler = cProfile.Profile()
    count = 30
    profiler.enable()
    if asynchronous:
        for _ in range(count):
            await run(source)
    else:
        for _ in range(count):
            run(source)
    profiler.disable()
    stats = pstats.Stats(profiler)
    rows = []
    for (filename, line, name), (primitive, calls, own, total, _) in stats.stats.items():
        if "lenspy" in Path(filename).parts or filename.endswith("effect_interpretation.py"):
            rows.append({"file": Path(filename).name, "line": line, "name": name,
                         "primitive_calls": primitive, "calls": calls,
                         "own_seconds": own, "cumulative_seconds": total})
    return {"operations": count, "functions": sorted(rows, key=lambda row: row["own_seconds"], reverse=True)}


async def worker(args):
    source_tree = Path(args.worker).resolve()
    sys.path.insert(0, str(source_tree))
    import lenspy

    origin = Path(lenspy.__file__).resolve()
    assert origin.is_relative_to(source_tree)
    cases = make_cases(lenspy, args.list_size)
    rows, profiles = {}, {}
    profile_names = {"sync/result_list", "sync/validated_rows", "async/no_sleep/result_list", "async/no_sleep/validated_rows"}
    for name, (source, factories, asynchronous) in cases.items():
        if args.match and not any(term in name for term in args.match):
            continue
        rows[name] = await measure(source, factories, asynchronous, args)
    if args.profile:
        for name in profile_names & rows.keys():
            source, factories, asynchronous = cases[name]
            profiles[name] = await profile_case(source, factories["lenspy"](), asynchronous)
    return {"version": lenspy.__version__, "origin": origin.relative_to(source_tree).as_posix(), "source_sha256": {
        path.name: hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(origin.parent.glob("*.py"))
    }, "cases": rows, "profiles": profiles}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", action="append", default=[], metavar="NAME=PATH")
    parser.add_argument("--worker", help=argparse.SUPPRESS)
    parser.add_argument("--list-size", type=int, default=1000)
    parser.add_argument("--samples", type=int, default=4)
    parser.add_argument("--rounds", type=int, default=2)
    parser.add_argument("--target-ms", type=int, default=25)
    parser.add_argument("--profile", action="store_true")
    parser.add_argument("--match", action="append", default=[])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if min(args.list_size - 1, args.samples, args.rounds, args.target_ms) < 1:
        parser.error("invalid measurement parameters")
    if args.worker:
        print(json.dumps(asyncio.run(worker(args))))
        return
    if not args.source or args.output is None:
        parser.error("provide named --source directories and --output")
    sources = dict(entry.split("=", 1) for entry in args.source)
    runs = {name: [] for name in sources}
    run_order = []
    for iteration in range(args.rounds):
        names = list(sources) if iteration % 2 == 0 else list(reversed(sources))
        for name in names:
            print(f"Measuring {name} (round {iteration + 1}/{args.rounds})", flush=True)
            command = [sys.executable, "-B", __file__, "--worker", sources[name],
                       "--list-size", str(args.list_size), "--samples", str(args.samples),
                       "--target-ms", str(args.target_ms)]
            if args.profile and iteration == 0:
                command.append("--profile")
            for term in args.match:
                command.extend(("--match", term))
            output = subprocess.run(command, capture_output=True, check=True, text=True, encoding="utf-8", timeout=300)
            runs[name].append(json.loads(output.stdout))
            run_order.append(name)

    medians = {}
    for name, measurements in runs.items():
        for case, row in measurements[0]["cases"].items():
            for phase, samples in row["samples_us"].items():
                for implementation in samples:
                    observations = [sample for run in measurements for sample in run["cases"][case]["samples_us"][phase][implementation]]
                    medians.setdefault(case, {}).setdefault(phase, {})[f"{name}/{implementation}"] = statistics.median(observations)
    report = {"python": sys.version, "platform": platform.platform(), "processor": platform.processor(),
              "benchmark_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "method": "Microseconds per operation; independent processes per release; alternating release and implementation order; preparation excludes optic construction; execution excludes preparation and event-loop startup. Same callback and equal result checked before timing; handwritten code specializes the known shapes and exact ValidationFailure constructor. sleep(0) only schedules. cProfile counts are separate from timed loops. Missing cases are unsupported by that release.",
              "parameters": {key: getattr(args, key) for key in ("list_size", "samples", "rounds", "target_ms", "profile", "match")},
              "run_order": run_order, "median_us": medians, "runs": runs}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"Raw samples and profiles: {args.output}", flush=True)


if __name__ == "__main__":
    main()
