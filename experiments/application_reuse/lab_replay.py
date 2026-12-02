"""Shared request lifecycle for the two pre-existing integration-lab consumers."""

import argparse
import hashlib
import json
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter_ns


LAB_REV = "54547fea6f40c2e4386b1a4785b24f84231db97a"


def options():
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", required=True, type=Path)
    parser.add_argument("--upstream", required=True, type=Path)
    parser.add_argument("--mode", choices=("profile", "timing"), required=True)
    parser.add_argument("--requests", required=True, type=int)
    parser.add_argument("--warmup", required=True, type=int)
    parser.add_argument("--seed", required=True, type=int)
    args = parser.parse_args()
    args.upstream = args.upstream.resolve()
    sys.path.insert(0, str(args.src.resolve()))
    return args


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-c", f"safe.directory={repo.as_posix()}", "-C", str(repo), *args]
    )


def hashed(data):
    return hashlib.sha256(data).hexdigest()


def lab_files(repo, scenario, paths):
    """Verify the loaded files against Git, allowing ordinary CRLF checkouts."""
    relative = Path("scenarios") / scenario
    folder = repo / relative
    receipts = {}
    for path in paths:
        blob = git(repo, "show", f"{LAB_REV}:{(relative / path).as_posix()}")
        if (folder / path).read_bytes().replace(b"\r\n", b"\n") != blob:
            raise ValueError(f"integration lab file differs from {LAB_REV}: {path}")
        receipts[path] = hashed(blob)
    return folder, {"integration_commit": LAB_REV, "lab_sha256_lf": receipts}


def replay(args, prepare, request, verify, roots, checks):
    """Time complete operations. Profile equivalent lifecycles in separate processes."""
    if args.mode == "profile":
        from optic_profile import OpticProfile

        context = OpticProfile()
    else:
        context = nullcontext()
    durations = {}
    snapshots = {}
    with context as profile:

        def phase(label):
            return profile.phase(label) if profile is not None else nullcontext()

        # A new service models a single invocation. A retained service models
        # several inputs on one configured exporter or Agent. Report separately.
        for name in ("new_service", "retained_service"):
            with phase(name + "_startup"):
                app = prepare() if name == "retained_service" else None
            if profile is not None and app is not None:
                snapshots["startup"] = profile.snapshot(roots(app))
            with phase(name + "_warmup"):
                for i in range(args.warmup):
                    request(app if app is not None else prepare(), i)
            last = None
            with phase(name + "_requests"):
                start = perf_counter_ns()
                for i in range(args.requests):
                    last = request(app if app is not None else prepare(), i)
                durations[name] = perf_counter_ns() - start
            checks[name] = verify(last, args.requests - 1)
            if profile is not None:
                snapshots[name] = profile.snapshot(
                    roots(app) if app is not None else {}
                )
    output = {"checks": checks}
    if args.mode == "profile":
        output.update(profile=profile.report(), snapshots=snapshots)
    else:
        output.update(
            elapsed_ns=durations, requests=dict.fromkeys(durations, args.requests)
        )
    print(json.dumps(output))
