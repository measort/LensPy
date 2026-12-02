"""Fresh process for the existing patched FastAPI item route at one LensPy revision."""

import argparse
import asyncio
import hashlib
import importlib.metadata
import importlib.util
import json
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from contextlib import contextmanager
from pathlib import Path


HERE = Path(__file__).resolve().parent
BENCHMARK = HERE.parents[1] / "benchmarks" / "realworld" / "run.py"
HELPER = "app.benchmark_update_lenspy"


def load_benchmark():
    spec = importlib.util.spec_from_file_location("fastapi_route_benchmark", BENCHMARK)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(upstream, *args):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={upstream.as_posix()}", "-C", str(upstream), *args],
        text=True,
    ).strip()


def sha(value):
    return hashlib.sha256(value).hexdigest()


def run(args):
    sys.path.insert(0, str(args.src))
    import lenspy

    if not Path(lenspy.__file__).samefile(args.src / "lenspy" / "__init__.py"):
        raise RuntimeError("worker did not import the selected LensPy revision")
    bench = load_benchmark()
    if git(args.upstream, "rev-parse", "HEAD") != bench.UPSTREAM_SHA:
        raise ValueError(f"expected upstream commit {bench.UPSTREAM_SHA}")
    if git(args.upstream, "status", "--porcelain", "--untracked-files=no"):
        raise ValueError("expected a clean upstream checkout")

    # Existing checks exercise all 16 cases, SQL writes, ORM identity and recovery.
    # One legacy block warmup and sample per scenario are outside the route timers.
    settings = argparse.Namespace(
        samples=1, requests=args.requests, warmup_requests=args.warmup,
        hotpath_iterations=1, warmup_hotpath=1, seed=args.seed,
    )
    elapsed_ns = {}
    persisted = {}

    def batch_done(arm, scenario, elapsed, state):
        elapsed_ns[scenario] = elapsed
        persisted[scenario] = state

    with tempfile.TemporaryDirectory(prefix="lenspy-fastapi-reuse-") as location:
        roots, diffs = bench.variants(args.upstream, Path(location))
        kwargs = {"arms": ("lenspy",), "completed_batch": batch_done}
        if args.mode == "timing":
            result = asyncio.run(bench.measure(args.upstream, roots, settings, **kwargs))
        else:
            # Import only after selecting the revision. Count on a separate replay.
            sys.path.insert(0, str(HERE))
            from optic_profile import OpticProfile

            instance_edits = defaultdict(Counter)
            current = "validation_and_warmup"
            snapshots = {}
            with OpticProfile() as profiler:
                def load_module(name, path):
                    with profiler.phase("startup"):
                        module = bench.load_file(name, path)
                    if name == HELPER:
                        names = {id(value): field for field, value in module.FIELDS.items()}
                        real_edit = module.edit

                        def counted_edit(optic, value):
                            instance_edits[current][names[id(optic)]] += 1
                            return real_edit(optic, value)

                        module.edit = counted_edit
                        snapshots["startup"] = profiler.snapshot(module.FIELDS)
                    return module

                @contextmanager
                def route_batch(arm, scenario):
                    nonlocal current
                    current = scenario
                    try:
                        with profiler.phase(f"route/{scenario}"):
                            yield
                    finally:
                        current = "validation_and_warmup"
                    if scenario == "empty_patch":
                        snapshots["after_routes"] = profiler.snapshot(sys.modules[HELPER].FIELDS)

                with profiler.phase("validation_and_warmup"):
                    result = asyncio.run(bench.measure(
                        args.upstream, roots, settings, **kwargs,
                        load_module=load_module, route_batch=route_batch,
                    ))
            profile = profiler.report()
            expected = {
                "title_only": {"title": args.requests},
                "description_only": {"description": args.requests},
                "both": {"title": args.requests, "description": args.requests},
                "empty_patch": {},
            }
            for scenario, counts in expected.items():
                if dict(instance_edits[scenario]) != counts:
                    raise AssertionError((scenario, instance_edits[scenario], counts))

    cases = {name: arms["lenspy"] for name, arms in result["correctness"].items()}
    checks = {
        "status_codes": {name: row["status"] for name, row in cases.items()},
        "cases_sha256": sha(json.dumps(cases, sort_keys=True).encode("utf-8")),
        "final_stored_rows": persisted,
        "sql_probe": result["sql_probes"]["lenspy"],
        "orm_identity": result["identity"]["lenspy"],
        "upstream_commit": bench.UPSTREAM_SHA,
        "patch_sha256": diffs["lenspy"]["patch_sha256"],
        "upstream_lock_sha256_lf": sha((args.upstream / "uv.lock").read_bytes().replace(b"\r\n", b"\n")),
        "packages": {
            name: importlib.metadata.version(name)
            for name in ("fastapi", "sqlmodel", "pydantic", "starlette", "httpx", "sqlalchemy", "pyjwt")
        },
    }
    output = {"checks": checks, "requests": dict.fromkeys(elapsed_ns, args.requests)}
    if args.mode == "timing":
        output["elapsed_ns"] = elapsed_ns
    else:
        output["profile"] = profile
        output["snapshots"] = snapshots
        output["edit_calls_by_phase_and_field"] = instance_edits
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--mode", choices=("timing", "profile"), required=True)
    parser.add_argument("--requests", type=int, required=True)
    parser.add_argument("--warmup", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    if args.requests < 1 or args.warmup < 0:
        parser.error("requests must be positive and warmup nonnegative")
    args.src, args.upstream = args.src.resolve(), args.upstream.resolve()
    print(json.dumps(run(args), separators=(",", ":")))
