"""Held-out, same-exporter crossover for the notebook end-to-end signals."""

import argparse
import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from unittest.mock import patch

import paired
from nbconvert_worker import (
    NOTEBOOKS,
    SOURCE,
    configure,
    digest,
    exporter,
    git,
    hashed,
    lab_files,
)


LANES = ["public", "duplicate", "matched", "handwritten", "schema"]
SEED = 14017


def invalid_export(cls, lane, path):
    """Compare the first failing validation, including whether the next filter ran."""
    from nbformat import ValidationError
    from schema_compile import RelaxedCompileReuse

    visited = []

    def corrupt(nb, resources):
        visited.append("corrupt")
        next(c for c in nb.cells if c.cell_type == "code").execution_count = "invalid"
        return nb, resources

    def later(nb, resources):
        visited.append("later")
        return nb, resources

    app, _ = exporter(cls)
    app._preprocessors[:0] = [corrupt, later]
    with RelaxedCompileReuse().activate() if lane == "schema" else nullcontext():
        try:
            app.from_filename(str(path))
        except ValidationError as exc:
            assert visited == ["corrupt"]
            return [type(exc).__name__, list(exc.absolute_path), exc.message, visited]
    raise AssertionError("invalid intermediate notebook passed validation")


def block(lab, order, index):
    from schema_compile import RelaxedCompileReuse, verify_compile_contract

    module = lab.modules["lenspy"]
    app, pre = exporter(module.ClearOutputPreprocessor)
    public = pre._clear
    clears = dict.fromkeys(LANES, public)
    for lane in ("matched", "handwritten"):
        pre._clear = public
        configure(pre, lane, module)
        clears[lane] = pre._clear
    assert clears["duplicate"] is public and clears["schema"] is public
    reference, _ = exporter(lab.modules["native"].ClearOutputPreprocessor)
    fixtures = list(zip(("inject", "library"), NOTEBOOKS, strict=True))
    if index % 2:
        fixtures.reverse()
    output = {}
    for name, relative in fixtures:
        data = git(lab.source, "show", f"{SOURCE}:{relative}")
        path = lab.temp / Path(relative).name
        path.write_bytes(data)
        original = json.loads(data)
        expected = digest(reference.from_filename(str(path))[0], original)
        pre._clear = public
        assert digest(app.from_filename(str(path))[0], original) == expected
        cache = RelaxedCompileReuse()

        def measure(lane):
            pre._clear = clears[lane]
            with cache.activate() if lane == "schema" else nullcontext():
                start = perf_counter_ns()
                wire, _ = app.from_filename(str(path))
                elapsed = perf_counter_ns() - start
            assert digest(wire, original) == expected
            return elapsed

        cold = measure("schema")
        observed = []
        for lane in order + order[::-1]:
            observed.append([lane, measure(lane)])
        output[name] = {
            "normalized_sha256": expected,
            "cache_cold_export_ns": cold,
            "samples": observed,
            "cache": cache.report(),
        }
        if index == 0:
            plain = invalid_export(module.ClearOutputPreprocessor, "public", path)
            assert (
                invalid_export(module.ClearOutputPreprocessor, "schema", path) == plain
            )
            output[name]["invalid_intermediate"] = plain
    if index == 0:
        output["schema_checks"] = verify_compile_contract()
    return output


def child(args, order):
    import lenspy

    assert Path(lenspy.__file__).resolve().parent == args.src.resolve() / "lenspy"
    repo = args.upstream.resolve()
    folder, provenance = lab_files(
        repo,
        "nbconvert_lab",
        (
            "lab.py",
            "patches/lenspy.patch",
            "patches/handwritten.patch",
            "uv.lock",
        ),
    )
    sys.path.insert(0, str(folder))
    import lab

    source = Path(
        os.environ.get("NBCONVERT_CHECKOUT", repo.parent / "nbconvert-source")
    ).resolve()
    assert lab.SOURCE_SHA == SOURCE
    with patch.object(lab, "git_bytes", git), lab.laboratory(source) as replay:
        result = block(replay, order, args.index)
    return dict(order=order, fixtures=result, provenance=provenance)


def summarize(blocks):
    comparisons = []
    for row in blocks:
        arms = {}
        for lane in LANES:
            timings = {}
            for name in ("inject", "library"):
                samples = row["fixtures"][name]["samples"]
                assert [kind for kind, _ in samples] == row["order"] + row["order"][
                    ::-1
                ]
                values = [ns for kind, ns in samples if kind == lane]
                timings[name] = dict(operations=len(values), elapsed_ns=sum(values))
            arms[lane] = {"timings": timings}
        comparisons.append({"arms": arms})
    return paired.summarize(comparisons, LANES)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--blocks", type=int, default=15)
    parser.add_argument("--index", type=int)
    parser.add_argument("--src", type=Path)
    args = parser.parse_args()
    if args.blocks % len(LANES) or args.blocks < len(LANES):
        parser.error("use full cycles of five blocks")
    orders = paired.schedule(LANES, args.blocks, SEED)
    if args.index is not None:
        print(json.dumps(child(args, orders[args.index])))
        return
    script = Path(__file__).resolve()
    with TemporaryDirectory() as temp:
        source, revision = paired.display_reuse.source_tree(
            paired.ROOT, paired.display_reuse.MAIN, Path(temp)
        )
        blocks = []
        for i in range(args.blocks):
            cmd = [
                sys.executable,
                "-I",
                "-B",
                "-c",
                paired.display_reuse.BOOTSTRAP,
                str(source),
                str(script),
                "--src",
                str(source),
                "--upstream",
                str(args.upstream.resolve()),
                "--blocks",
                str(args.blocks),
                "--index",
                str(i),
            ]
            blocks.append(json.loads(subprocess.check_output(cmd)))
            print(f"same-exporter block {i + 1}/{args.blocks}", flush=True)
    harness = [
        script,
        script.with_name("schema_compile.py"),
        script.with_name("nbconvert_worker.py"),
        Path(paired.__file__),
    ]
    result = dict(
        lenspy=revision,
        host=json.loads(
            subprocess.check_output(
                [sys.executable, "-I", "-c", paired.display_reuse.RUNTIME]
            )
        ),
        harness_commit=git(paired.ROOT, "rev-parse", "HEAD").decode().strip(),
        harness_sha256_lf={
            f.name: hashed(f.read_bytes().replace(b"\r\n", b"\n")) for f in harness
        },
        seed=SEED,
        lanes=LANES,
        blocks=blocks,
        summary=summarize(blocks),
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
