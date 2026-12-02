"""Compare the actual public modify methods in a Git revision and a candidate."""

import argparse
import gc
import hashlib
import io
import json
import platform
import statistics
import subprocess
import sys
import tempfile
import tracemalloc
import zipfile
from pathlib import Path
from time import perf_counter_ns


def worker(source, iterations, memory_owners):
    sys.path.insert(0, str(source))
    import lenspy

    if not Path(lenspy.__file__).samefile(source / "lenspy" / "__init__.py"):
        raise RuntimeError(f"worker imported LensPy from an unexpected tree: {lenspy.__file__}")
    keys = tuple(f"key_{i}" for i in range(32))

    def build(depth):
        optic = lenspy.item(keys[0], dict)
        for i in range(1, depth):
            optic = optic >> lenspy.item(keys[i], dict)
        return optic

    def identity(value):
        return value

    if memory_owners:
        gc.collect()
        tracemalloc.start()
        owners = [build(8) for _ in range(memory_owners)]
        gc.collect()
        built, build_peak = tracemalloc.get_traced_memory()
        tracemalloc.reset_peak()
        for optic in owners:
            optic.modify(identity)
        gc.collect()
        warm, warm_peak = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        return {
            "depth": 8, "owners": memory_owners, "built": built,
            "warm": warm, "build_peak": build_peak, "warm_peak": warm_peak,
            "optic_shallow": sys.getsizeof(owners[0]),
        }

    result = {}
    for depth in (1, 8, 32):
        def one_shot():
            build(depth).modify(identity)

        warm_root = build(depth)
        def warm():
            warm_root.modify(identity)

        for _ in range(30):
            warm()
            one_shot()
        rows = {}
        for phase in ("construct_bind", "cold_bind", "warm_bind"):
            if phase == "cold_bind":
                owners = [build(depth) for _ in range(iterations)]
                gc.collect()
                start = perf_counter_ns()
                for optic in owners:
                    optic.modify(identity)
            else:
                action = warm if phase == "warm_bind" else one_shot
                gc.collect()
                start = perf_counter_ns()
                for _ in range(iterations):
                    action()
            rows[phase] = (perf_counter_ns() - start) / iterations
        result[str(depth)] = rows
    return result


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={repo.as_posix()}", "-C", str(repo), *args]
    )


def digest(source):
    hashes = {}
    for path in sorted((source / "lenspy").rglob("*.py")):
        hashes[path.relative_to(source).as_posix()] = hashlib.sha256(
            path.read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
    return hashes


def acquire(source, iterations, memory_owners=0):
    command = [
        sys.executable, "-I", "-B", str(Path(__file__).resolve()),
        "--worker", str(source), "--iterations", str(iterations),
        "--memory-owners", str(memory_owners),
    ]
    return json.loads(subprocess.check_output(command))


def run(args):
    repo = args.repo.resolve()
    base = git(repo, "rev-parse", "--verify", f"{args.baseline}^{{commit}}").decode().strip()
    # Isolate imports in fresh processes. Never substitute a simulated bind for
    # the shipping method; both sources include their own complete class layout.
    with tempfile.TemporaryDirectory() as temp:
        archive = git(repo, "archive", "--format=zip", base, "src/lenspy")
        with zipfile.ZipFile(io.BytesIO(archive)) as files:
            files.extractall(temp)
        sources = {"main": Path(temp) / "src", "candidate": repo / "src"}
        raw = {name: [] for name in sources}
        for i in range(args.samples):
            for name in (sources if i % 2 == 0 else reversed(sources)):
                raw[name].append(acquire(sources[name], args.iterations))
        memory = {
            name: acquire(source, args.iterations, args.memory_owners)
            for name, source in sources.items()
        }
        hashes = {name: digest(source) for name, source in sources.items()}
    medians = {
        name: {
            depth: {
                phase: statistics.median(row[depth][phase] for row in samples)
                for phase in phases
            }
            for depth, phases in samples[0].items()
        }
        for name, samples in raw.items()
    }
    return {
        "python": sys.version, "platform": platform.platform(), "baseline": base,
        "candidate_checkout_head": git(repo, "rev-parse", "HEAD").decode().strip(),
        "source_sha256_lf": hashes, "rounds": args.samples,
        "iterations_per_round": args.iterations,
        "method": "Two stock source trees, isolated interpreter per lane per round, alternating lane order. Same item-based optics and identity callback. 30 warmups per depth. Cold binds use distinct prebuilt roots; warm binds reuse one primed root. Full construct-and-bind includes optic/Update disposal. Units are ns/bind. Tracemalloc runs in independent fresh processes.",
        "raw_ns": raw, "median_ns": medians, "memory_bytes": memory,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path)
    parser.add_argument("--baseline", default="becff4d7755fd21278a0d8d643e477cfae76e12c")
    parser.add_argument("--samples", type=int, default=9)
    parser.add_argument("--iterations", type=int, default=150)
    parser.add_argument("--memory-owners", type=int, default=1000)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker, args.iterations, args.memory_owners)))
        return
    if not args.repo or min(args.samples, args.iterations, args.memory_owners) < 1:
        parser.error("--repo and positive sample, iteration and memory counts are required")
    report = json.dumps(run(args), indent=2) + "\n"
    if args.output:
        args.output.write_text(report, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(report)


if __name__ == "__main__":
    main()
