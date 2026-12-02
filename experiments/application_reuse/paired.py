"""Compare two exact LensPy source revisions on a separate application's workload."""

from __future__ import annotations

import argparse
import io
import json
import math
import random
import statistics
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path


MAIN = "becff4d7755fd21278a0d8d643e477cfae76e12c"
CANDIDATE = "b7b8fda494252505404149880d9c931b5695ff0a"

# Isolated mode ignores ambient PYTHONPATH and does not add the worker directory.
# Expose the two selected directories explicitly. Check the actual package after
# each worker, including profile workers that instrument imports themselves.
BOOTSTRAP = """
import runpy, sys
from pathlib import Path
source, script = map(Path, sys.argv[1:3])
sys.argv = [str(script), *sys.argv[3:]]
sys.path[:0] = [str(source), str(script.parent)]
try:
    runpy.run_path(str(script), run_name="__main__")
except SystemExit as exit_status:
    if exit_status.code not in (None, 0):
        raise
package = (source / "lenspy").resolve()
if not Path(sys.modules["lenspy"].__file__).samefile(package / "__init__.py"):
    raise RuntimeError("worker imported another LensPy revision")
for name, module in sys.modules.copy().items():
    if name.startswith("lenspy.") and not Path(module.__file__).resolve().is_relative_to(package):
        raise RuntimeError(f"{name} came from outside the selected revision")
"""

RUNTIME = """
import importlib.metadata, json, platform, sys, time
print(json.dumps({
    "python": sys.version,
    "platform": platform.platform(),
    "architecture": platform.machine(),
    "clock": vars(time.get_clock_info("perf_counter")),
    "packages": {d.metadata["Name"]: d.version for d in importlib.metadata.distributions()},
}))
"""


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={repo.as_posix()}", "-C", str(repo), *args]
    )


def source_tree(repo, reference, target):
    commit = (
        git(repo, "rev-parse", "--verify", f"{reference}^{{commit}}").decode().strip()
    )
    tree = git(repo, "rev-parse", f"{commit}:src/lenspy").decode().strip()
    archive = git(repo, "archive", "--format=zip", commit, "src/lenspy")
    with zipfile.ZipFile(io.BytesIO(archive)) as files:
        files.extractall(target)
    return target / "src", {"commit": commit, "package_git_tree": tree}


def run_worker(args, source, mode, seed):
    worker = args.worker.resolve()
    command = [
        str(args.python),
        "-I",
        "-B",
        "-c",
        BOOTSTRAP,
        str(source),
        str(worker),
        "--src",
        str(source),
        "--upstream",
        str(args.upstream.resolve()),
        "--mode",
        mode,
        "--requests",
        str(args.requests),
        "--warmup",
        str(args.warmup),
        "--seed",
        str(seed),
    ]
    report = json.loads(subprocess.check_output(command))
    if "checks" not in report:
        raise ValueError(f"{worker.name} did not report semantic checks")
    if mode == "timing":
        times, counts = report["elapsed_ns"], report["requests"]
        if (
            not times
            or times.keys() != counts.keys()
            or any(
                type(n) is not int or n <= 0
                for n in (*times.values(), *counts.values())
            )
        ):
            raise ValueError(
                "timing requires positive elapsed_ns and request counts per scenario"
            )
    return report


def orders(count, seed):
    """Randomize the first arm independently per block of two opposite orders."""
    rng = random.Random(seed)
    names = ["main", "candidate"]
    schedule = []
    while len(schedule) < count:
        first = rng.sample(names, k=2)
        schedule.extend((first, first[::-1]))
    return schedule[:count]


def measure_pairs(args, sources, mode, count, seed):
    pairs = []
    for index, order in enumerate(orders(count, seed)):
        pair_seed = seed + index
        results = {
            arm: run_worker(args, sources[arm], mode, pair_seed) for arm in order
        }
        main, candidate = results["main"], results["candidate"]
        if main["checks"] != candidate["checks"]:
            raise ValueError(
                f"{mode} pair {index + 1} produced different application outputs"
            )
        if mode == "timing" and main["requests"] != candidate["requests"]:
            raise ValueError(
                f"timing pair {index + 1} measured different amounts of work"
            )
        pairs.append({"seed": pair_seed, "order": order, "arms": results})
    return pairs


def median_interval(values):
    """Central order statistics for a median; binomial coverage under iid pairs."""
    ordered = sorted(values)
    n = len(ordered)
    k = 0
    tail = 1
    # k denotes the number discarded at either end. The endpoints use the
    # widest available bounds for small n, even if coverage is below 95%.
    for trim in range(1, n // 2):
        next_tail = tail + math.comb(n, trim)
        if 1 - 2 * next_tail / 2**n < 0.95:
            break
        k, tail = trim, next_tail
    return {
        "bounds_pct": [ordered[k], ordered[-k - 1]],
        "nominal_coverage": 1 - 2 * tail / 2**n,
        "pairs": n,
    }


def summarize(pairs):
    scenarios = pairs[0]["arms"]["main"]["elapsed_ns"].keys()
    by_case = {name: [] for name in scenarios}
    for pair in pairs:
        a, b = pair["arms"]["main"], pair["arms"]["candidate"]
        if a["elapsed_ns"].keys() != scenarios:
            raise ValueError("different scenarios across timing pairs")
        for key in scenarios:
            count = a["requests"][key]
            by_case[key].append(
                (
                    a["elapsed_ns"][key] / count / 1000,
                    b["elapsed_ns"][key] / count / 1000,
                )
            )
    result = {}
    for case, values in by_case.items():
        main, candidate = zip(*values, strict=True)
        changes = [(b / a - 1) * 100 for a, b in values]
        result[case] = {
            "main_median_us": statistics.median(main),
            "candidate_median_us": statistics.median(candidate),
            "paired_median_delta_us": statistics.median(b - a for a, b in values),
            "paired_median_delta_pct": statistics.median(changes),
            "paired_delta_pct": changes,
            "paired_median_interval": median_interval(changes),
            "candidate_faster_pairs": sum(b < a for a, b in values),
        }
    return result


def run(args):
    repo = args.repo.resolve()
    runtime = json.loads(
        subprocess.check_output([str(args.python), "-I", "-c", RUNTIME])
    )
    with tempfile.TemporaryDirectory(prefix="lenspy-app-paired-") as temporary:
        sources, revisions = {}, {}
        for arm, revision in (("main", args.baseline), ("candidate", args.candidate)):
            sources[arm], revisions[arm] = source_tree(
                repo, revision, Path(temporary) / arm
            )
        timing = measure_pairs(args, sources, "timing", args.pairs, args.seed)
        # Separate children keep profiling hooks, forced collections and allocation
        # tracing out of the timed end-to-end requests.
        profiles = measure_pairs(
            args, sources, "profile", args.profile_pairs, args.seed + args.pairs
        )
    return {
        "worker": args.worker.name,
        "revisions": revisions,
        "runtime": runtime,
        "settings": {
            key: getattr(args, key)
            for key in ("requests", "warmup", "pairs", "profile_pairs", "seed")
        },
        "method": (
            "Fresh sequential applications per arm and pair with the same interpreter, dependencies and workload seed. "
            "Randomized AB/BA blocks balance measurement order. Timing uses the worker's uninstrumented application batches. "
            "Delta is 100*(candidate/main-1) within each pair. Intervals use binomial order statistics across process pairs; "
            "nominal coverage assumes independent pairs with a common continuous median. They describe one replay on one host. "
            "Profile workers run separately after timing."
        ),
        "summary": summarize(timing),
        "timing_pairs": timing,
        "profile_pairs": profiles,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--repo", type=Path, default=Path(__file__).resolve().parents[2]
    )
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--baseline", default=MAIN)
    parser.add_argument("--candidate", default=CANDIDATE)
    parser.add_argument("--pairs", type=int, default=12)
    parser.add_argument("--profile-pairs", type=int, default=1)
    parser.add_argument("--requests", type=int, default=32)
    parser.add_argument("--warmup", type=int, default=8)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.pairs, args.profile_pairs, args.requests) < 1 or args.warmup < 0:
        parser.error("pairs and requests must be positive and warmup nonnegative")
    report = run(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )
    print(
        f"{args.worker.name}: {args.pairs} timing pairs, {args.profile_pairs} profile pairs -> {args.output}"
    )


if __name__ == "__main__":
    main()
