"""Compare retained immutable cell transforms inside the pinned NotebookExporter."""

import argparse
import json
import os
import sys
from copy import deepcopy
from importlib.metadata import version
from inspect import getclosurevars
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "application_reuse"))
from lab_replay import git, hashed, lab_files


SOURCE = "3793bf8574408dc6c38266b8c9a80be015285386"
NOTEBOOKS = (
    "tests/exporters/files/notebook_inject.ipynb",
    "docs/source/nbconvert_library.ipynb",
)


def handwritten(pre):
    """Clear a NotebookNode without allocating either _OutputFields tuple."""
    from nbformat import NotebookNode

    def clear(cell):
        outputs = cell.outputs
        execution_count = cell.execution_count
        metadata = cell.get("metadata")
        remove = pre.remove_metadata_fields.intersection(metadata or ())
        if not outputs and execution_count is None and not remove:
            return cell
        result = NotebookNode(cell)
        if outputs:
            result.outputs = []
        result.execution_count = None
        if metadata is None:
            result.pop("metadata", None)
        elif remove:
            metadata = NotebookNode(metadata)
            for key in remove:
                del metadata[key]
            result.metadata = metadata
        return result

    return clear


def configure(pre, lane, module):
    update = pre._clear
    parts = getclosurevars(update._run).nonlocals
    get, body, put = parts["get"], parts["body"], parts["put"]
    assert (
        update.backend == "fast"
        and get is module._get_fields
        and put is module._put_fields
    )

    def matched(source):
        return put(source, body(get(source)))

    pre._clear = {
        "public": update,
        "residual": update._run,
        "matched": matched,
        "handwritten": handwritten(pre),
    }[lane]
    return get, body, put


def exporter(cls):
    import nbconvert.preprocessors as preprocessors
    from nbconvert import NotebookExporter
    from traitlets.config import Config

    cfg = Config()
    cfg.ClearOutputPreprocessor.enabled = True
    with patch.object(preprocessors, "ClearOutputPreprocessor", cls):
        app = NotebookExporter(config=cfg)
    (clear,) = (p for p in app._preprocessors if type(p) is cls and p.enabled)
    return app, clear


def digest(wire, original):
    doc = json.loads(wire)
    for cell, before in zip(doc["cells"], original["cells"], strict=True):
        if "id" not in before:
            cell.pop("id", None)
        if cell["cell_type"] == "code":
            assert cell["outputs"] == [] and cell["execution_count"] is None
    return hashed(json.dumps(doc, ensure_ascii=False, sort_keys=True).encode())


def cell_contract(lab, pre):
    from nbformat import NotebookNode

    hand = lab.prepare("handwritten")
    resources = {}
    pre.remove_metadata_fields = {"test_field"}
    try:
        for case in (
            "changed",
            "clean",
            "metadata_only",
            "markdown",
            "outputs_only",
            "count_only",
        ):
            cell = lab.example(
                case if case in ("changed", "metadata_only", "markdown") else "clean"
            )
            if case == "outputs_only":
                cell.outputs = lab.example("changed").outputs
            if case == "count_only":
                cell.execution_count = 42
            cell.metadata.keep = {"nested": ["shared"]}
            old_meta = cell.metadata
            old_outputs = cell.get("outputs")
            old_entries = tuple(old_outputs or ())
            before = deepcopy(cell)
            out, res = pre.preprocess_cell(cell, resources, 1)
            expected, _ = hand.preprocess_cell(deepcopy(before), resources, 1)
            assert type(out) is NotebookNode and out == expected and res is resources
            assert (
                cell == before
                and cell.metadata is old_meta
                and cell.get("outputs") is old_outputs
            )
            assert all(
                a is b for a, b in zip(old_entries, old_outputs or (), strict=True)
            )
            assert (out is cell) == (case in ("clean", "markdown"))
            assert (out.get("outputs") is old_outputs) == (
                case not in ("changed", "outputs_only")
            )
            assert (out.metadata is old_meta) == (
                case not in ("changed", "metadata_only")
            )
            assert (
                type(out.metadata) is NotebookNode
                and out.metadata.keep is old_meta.keep
            )
            assert pre.preprocess_cell(out, resources, 2)[0] is out
        # The callback must consult the *current* trait value after binding.
        pre.remove_metadata_fields = {"custom"}
        cell = lab.example("changed")
        cell.metadata.custom = False
        out = pre.preprocess_cell(cell, resources, 0)[0]
        assert "custom" not in out.metadata and "test_field" in out.metadata
        for metadata in ("absent", "null"):
            cell = lab.example("changed")
            if metadata == "absent":
                cell.pop("metadata")
            else:
                cell.metadata = None
            before = deepcopy(cell)
            assert (
                "metadata" not in pre.preprocess_cell(cell, resources, 0)[0]
                and cell == before
            )
        errors = {}
        for missing in ("outputs", "execution_count", "cell_type"):
            cell = lab.example("changed")
            del cell[missing]
            before = deepcopy(cell)
            try:
                pre.preprocess_cell(cell, resources, 0)
            except AttributeError as exc:
                errors[missing] = [type(exc).__name__, str(exc)]
            else:
                raise AssertionError(f"missing {missing} was accepted")
            assert cell == before
        return {
            "fixture_cases": 6,
            "dynamic_config": True,
            "missing_or_null_metadata": True,
            "errors": errors,
        }
    finally:
        pre.remove_metadata_fields = {"collapsed", "scrolled"}


def hot_time(function, rows, operations, warmup):
    """Time full passes over real immutable inputs, including an identical loop per lane."""
    passes = max(1, operations // len(rows))
    for _ in range(warmup):
        for row in rows:
            function(row)
    start = perf_counter_ns()
    for _ in range(passes):
        for row in rows:
            function(row)
    return {"elapsed_ns": perf_counter_ns() - start, "operations": passes * len(rows)}


def put_time(put, pairs, operations, warmup):
    passes = max(1, operations // len(pairs))
    for _ in range(warmup):
        for cell, fields in pairs:
            put(cell, fields)
    start = perf_counter_ns()
    for _ in range(passes):
        for cell, fields in pairs:
            put(cell, fields)
    return {"elapsed_ns": perf_counter_ns() - start, "operations": passes * len(pairs)}


def export_time(app, filename, operations, warmup):
    for _ in range(warmup):
        app.from_filename(filename)
    start = perf_counter_ns()
    for _ in range(operations):
        output, _resources = app.from_filename(filename)
    return {"elapsed_ns": perf_counter_ns() - start, "operations": operations}, output


def observe_export(app, pre, filename):
    clear = pre._clear
    changed = []
    clean = []

    def observe(cell):
        result = clear(cell)
        (clean if cell is result else changed).append(cell)
        return result

    with patch.object(pre, "_clear", observe):
        wire, _resources = app.from_filename(filename)
    return wire, changed, clean


def run(args, lab, provenance):
    module = lab.modules["lenspy"]
    app, pre = exporter(module.ClearOutputPreprocessor)
    get, body, put = configure(pre, args.lane, module)
    checks = {"cell_contract": cell_contract(lab, pre)}
    timings = {}
    diagnostics = {}
    fixtures = {}
    groups = {}
    native, _ = exporter(lab.modules["native"].ClearOutputPreprocessor)
    reference, _ = exporter(lab.modules["handwritten"].ClearOutputPreprocessor)
    for name, relative in zip(("inject", "library"), NOTEBOOKS, strict=True):
        blob = git(lab.source, "show", f"{SOURCE}:{relative}")
        filename = str(lab.temp / Path(relative).name)
        Path(filename).write_bytes(blob)
        before = json.loads(blob)
        expected = digest(native.from_filename(filename)[0], before)
        assert digest(reference.from_filename(filename)[0], before) == expected
        wire, changed, clean = observe_export(app, pre, filename)
        assert digest(wire, before) == expected
        fixtures[name] = (filename, before, expected)
        code = sum(cell["cell_type"] == "code" for cell in before["cells"])
        assert len(changed) + len(clean) == code
        assert all(pre._clear(cell) is not cell for cell in changed)
        assert all(pre._clear(cell) is cell for cell in clean)
        provenance[name] = {
            "path": relative,
            "sha256": hashed(blob),
            "cells": len(before["cells"]),
            "code": code,
            "changed": len(changed),
            "noop": len(clean),
        }
        if name == "inject":
            groups["changed"] = changed
        else:
            groups["noop"] = clean
    for name, (filename, before, expected) in fixtures.items():
        timing, output = export_time(app, filename, args.operations, args.warmup)
        assert digest(output, before) == expected
        timings["e2e_" + name] = timing
        checks[name + "_normalized_sha256"] = expected
    for name, rows in groups.items():
        assert rows
        timings["hot_" + name] = hot_time(
            pre._clear, rows, args.hot_iterations, args.warmup
        )
    # Component timings use already materialized inputs. Independent clocks include
    # loop/dispatch overhead; subtracting or summing these rows is inappropriate.
    if args.lane == "public":
        for name, rows in groups.items():
            fields = [get(row) for row in rows]
            pairs = list(zip(rows, map(body, fields), strict=True))
            diagnostics[name] = {
                "get": hot_time(get, rows, args.hot_iterations, args.warmup),
                "callback": hot_time(body, fields, args.hot_iterations, args.warmup),
                "put": put_time(put, pairs, args.hot_iterations, args.warmup),
                "identity_call": hot_time(
                    lambda x: x, rows, args.hot_iterations, args.warmup
                ),
            }
    return dict(
        timings=timings, checks=checks, provenance=provenance, diagnostics=diagnostics
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument(
        "--lane",
        choices=("public", "residual", "matched", "handwritten"),
        required=True,
    )
    for flag in ("hot-iterations", "operations", "warmup", "seed"):
        parser.add_argument("--" + flag, type=int, required=True)
    args = parser.parse_args()
    if args.hot_iterations < 1 or args.operations < 1 or args.warmup < 0:
        parser.error("positive timed counts and nonnegative warmup required")
    sys.path.insert(0, str(args.src.resolve()))
    import lenspy

    assert Path(lenspy.__file__).resolve().is_relative_to(args.src.resolve())
    args.upstream = args.upstream.resolve()
    lab_dir, provenance = lab_files(
        args.upstream,
        "nbconvert_lab",
        ("lab.py", "patches/lenspy.patch", "patches/handwritten.patch", "uv.lock"),
    )
    sys.path.insert(0, str(lab_dir))
    import lab

    assert version("nbconvert") == "7.17.2" and lab.SOURCE_SHA == SOURCE
    provenance.update(
        upstream_commit=SOURCE,
        nbconvert=version("nbconvert"),
        nbformat=version("nbformat"),
    )
    source = Path(
        os.environ.get("NBCONVERT_CHECKOUT", args.upstream.parent / "nbconvert-source")
    )
    # Use #15's per-checkout Git reader for this subprocess only. It also
    # handles workspaces owned by a different Windows account.
    with (
        patch.object(lab, "git_bytes", git),
        lab.laboratory(source.resolve()) as replay,
    ):
        print(json.dumps(run(args, replay, provenance)))


if __name__ == "__main__":
    main()
