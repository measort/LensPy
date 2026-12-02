"""Measure application Update implementations in balanced, fresh-process blocks."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import random
import statistics
import subprocess
import sys
import tempfile
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
PREVIOUS = ROOT / "experiments" / "application_reuse" / "paired.py"
# Load the exact controller helpers used by the preceding two-revision study.
spec = spec_from_file_location("display_reuse_paired", PREVIOUS)
assert spec is not None and spec.loader is not None
display_reuse = module_from_spec(spec)
spec.loader.exec_module(display_reuse)


def schedule(lanes, blocks, seed):
    """Randomized Latin squares; every complete cycle balances time position."""
    rng = random.Random(seed)
    rows = []
    while len(rows) < blocks:
        labels = rng.sample(lanes, len(lanes))
        for shift in rng.sample(range(len(lanes)), len(lanes)):
            rows.append(labels[shift:] + labels[:shift])
    return rows[:blocks]


def sample(args, source, lane, seed):
    command = [
        str(args.python),
        "-I",
        "-B",
        "-c",
        display_reuse.BOOTSTRAP,
        str(source),
        str(args.worker.resolve()),
        "--src",
        str(source),
        "--upstream",
        str(args.upstream.resolve()),
        "--lane",
        lane,
        "--seed",
        str(seed),
        "--hot-iterations",
        str(args.hot_iterations),
        "--operations",
        str(args.operations),
        "--warmup",
        str(args.warmup),
    ]
    report = json.loads(subprocess.check_output(command))
    for name in ("timings", "checks", "provenance"):
        if not isinstance(report.get(name), dict) or not report[name]:
            raise ValueError(f"{lane}: missing {name}")
    for name, measured in report["timings"].items():
        if any(
            type(measured.get(field)) is not int or measured[field] <= 0
            for field in ("elapsed_ns", "operations")
        ):
            raise ValueError(f"{lane}/{name}: invalid duration or operation count")
    return report


def counts(report):
    return {k: v["operations"] for k, v in report["timings"].items()}


def validate_block(arms):
    reference, *others = arms.values()
    for other in others:
        if reference["checks"] != other["checks"]:
            raise ValueError("application outcomes differ within the block")
        if counts(reference) != counts(other):
            raise ValueError("measured workloads differ within the block")
        if reference["provenance"] != other["provenance"]:
            raise ValueError("source or fixture identity differs within the block")


def summarize(blocks, lanes):
    first = blocks[0]["arms"][lanes[0]]
    summary = {}
    for name in first["timings"]:
        samples = {}
        for lane in lanes:
            timings = [b["arms"][lane]["timings"][name] for b in blocks]
            samples[lane] = [t["elapsed_ns"] / t["operations"] for t in timings]
        contrasts = {}
        for base, alt in itertools.combinations(lanes, 2):
            pairs = list(zip(samples[base], samples[alt], strict=True))
            deltas = [right - left for left, right in pairs]
            pct = [100 * (right / left - 1) for left, right in pairs]
            contrasts[f"{alt}_vs_{base}"] = {
                "median_delta_ns": statistics.median(deltas),
                "median_delta_pct": statistics.median(pct),
                "delta_pct_interval": display_reuse.median_interval(pct),
                "alt_faster_blocks": sum(d < 0 for d in deltas),
            }
        summary[name] = {
            "lane_median_ns_per_op": {
                lane: statistics.median(values) for lane, values in samples.items()
            },
            "contrasts": contrasts,
        }
    return summary


def harness_receipt(worker):
    # The selected LensPy package is separately identified by its Git tree.
    # Record the actual research sources, including local edits at run time.
    files = [
        Path(__file__).resolve(),
        worker,
        PREVIOUS,
        PREVIOUS.parent / "lab_replay.py",
    ]
    if worker.name == "pydantic_ai_worker.py":
        files.append(worker.with_name("history_checks.py"))
    hashes = {}
    for path in files:
        key = path.relative_to(ROOT).as_posix()
        hashes[key] = hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
    return {
        "checkout_head": display_reuse.git(ROOT, "rev-parse", "HEAD").decode().strip(),
        "sha256_lf": hashes,
    }


def run(args):
    runtime = json.loads(
        subprocess.check_output([str(args.python), "-I", "-c", display_reuse.RUNTIME])
    )
    harness = harness_receipt(args.worker.resolve())
    blocks = []
    with tempfile.TemporaryDirectory(prefix="lenspy-hotpath-") as temp:
        source, revision = display_reuse.source_tree(ROOT, args.revision, Path(temp))
        orders = schedule(args.lanes, args.blocks, args.seed)
        for index, order in enumerate(orders):
            seed = args.seed + index
            arms = {lane: sample(args, source, lane, seed) for lane in order}
            validate_block(arms)
            if blocks:
                initial = blocks[0]["arms"][args.lanes[0]]["timings"]
                if arms[order[0]]["timings"].keys() != initial.keys():
                    raise ValueError("measured scenarios differ across blocks")
            blocks.append({"seed": seed, "order": order, "arms": arms})
            print(f"{args.worker.stem}: block {index + 1}/{args.blocks}", flush=True)
    return {
        "lenspy": revision,
        "harness": harness,
        "runtime": runtime,
        "settings": {
            key: getattr(args, key)
            for key in (
                "lanes",
                "blocks",
                "hot_iterations",
                "operations",
                "warmup",
                "seed",
            )
        },
        "method": (
            "One fresh process per lane per block, same workload seed within a block. "
            "Each complete cycle (one block per lane) places every lane once in each "
            "position. Intervals are pointwise binomial intervals for the median of "
            "100*(alternative/base-1) across blocks. Nominal coverage assumes "
            "independent blocks with a common continuous median. The sign favors "
            "the alternative when negative. Compare directly measured boundaries."
        ),
        "summary": summarize(blocks, args.lanes),
        "blocks": blocks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", type=Path, required=True)
    parser.add_argument("--python", type=Path, default=Path(sys.executable))
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--lanes", nargs="+", required=True)
    parser.add_argument("--revision", default=display_reuse.MAIN)
    parser.add_argument("--blocks", type=int, default=12)
    parser.add_argument("--hot-iterations", type=int, default=10000)
    parser.add_argument("--operations", type=int, default=4)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--seed", type=int, default=20261202)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if len(set(args.lanes)) != len(args.lanes) or len(args.lanes) < 2:
        parser.error("choose at least two distinct lanes")
    if min(args.blocks, args.hot_iterations, args.operations, args.warmup) < 1:
        parser.error("block, iteration, operation and warmup counts must be positive")
    report = run(args)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
