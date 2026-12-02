"""Attribute retained public NotebookExporter requests using nested wall clocks."""

import argparse
import json
import os
import platform
import sys
from collections import defaultdict
from contextlib import ExitStack
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns
from unittest.mock import patch

from nbconvert_worker import NOTEBOOKS, SOURCE, digest, exporter, git, hashed, lab_files


class Recorder:
    def __init__(self):
        self.path = ""
        self.rows = defaultdict(lambda: dict(calls=0, inclusive_ns=0, self_ns=0))

    def wrap(self, label, function):
        def timed(*args, **kwargs):
            parent = self.path
            path = f"{parent}/{label}" if parent else label
            self.path = path
            start = perf_counter_ns()
            try:
                return function(*args, **kwargs)
            finally:
                elapsed = perf_counter_ns() - start
                self.path = parent
                row = self.rows[path]
                row["calls"] += 1
                row["inclusive_ns"] += elapsed
                row["self_ns"] += elapsed
                if parent:
                    self.rows[parent]["self_ns"] -= elapsed

        return timed


def run(args, lab, provenance):
    import fastjsonschema
    import nbformat
    from nbconvert.exporters import exporter as exporter_module
    from nbconvert.exporters import notebook
    from nbformat import validator

    for module in (exporter_module, notebook):
        path = f"nbconvert/exporters/{Path(module.__file__).name}"
        data = git(lab.source, "show", f"{SOURCE}:{path}")
        assert Path(module.__file__).read_bytes().replace(b"\r\n", b"\n") == data
        provenance[path] = hashed(data)
    provenance["validator_backend"] = validator.get_current_validator().name
    for module in (validator, nbformat, fastjsonschema):
        provenance[module.__name__ + "_sha256_lf"] = hashed(
            Path(module.__file__).read_bytes().replace(b"\r\n", b"\n")
        )
    app, pre = exporter(lab.modules["lenspy"].ClearOutputPreprocessor)
    native, _ = exporter(lab.modules["native"].ClearOutputPreprocessor)
    provenance["optimistic_validation"] = app.optimistic_validation
    provenance["preprocessors"] = [
        {"class": type(p).__name__, "enabled": p.enabled} for p in app._preprocessors
    ]
    result = {}
    for name, path in zip(("inject", "library"), NOTEBOOKS, strict=True):
        blob = git(lab.source, "show", f"{SOURCE}:{path}")
        original = json.loads(blob)
        code = sum(cell["cell_type"] == "code" for cell in original["cells"])
        filename = lab.temp / Path(path).name
        filename.write_bytes(blob)
        expected = digest(native.from_filename(str(filename))[0], original)
        for _ in range(args.warmup):
            assert digest(app.from_filename(str(filename))[0], original) == expected
        timer = Recorder()
        samples = []
        with ExitStack() as stack:
            for owner, attr, label in (
                (nbformat, "read", "read"),
                (app, "_preprocess", "preprocess"),
                (nbformat, "writes", "write"),
                (app, "_validate_preprocessor", "post_filter_validation"),
                (pre, "_clear", "public_update"),
                (validator, "get_validator", "get_validator"),
                (fastjsonschema, "compile", "compile_schema"),
            ):
                stack.enter_context(
                    patch.object(owner, attr, timer.wrap(label, getattr(owner, attr)))
                )
            export = timer.wrap("export", app.from_filename)
            for _ in range(args.operations):
                wire, _resources = export(str(filename))
                assert digest(wire, original) == expected
                rows = dict(timer.rows)
                assert rows["export/preprocess/public_update"]["calls"] == code
                assert (
                    sum(row["self_ns"] for row in rows.values())
                    == rows["export"]["inclusive_ns"]
                )
                samples.append(rows)
                timer.rows.clear()
        result[name] = {
            "path": path,
            "sha256": hashed(blob),
            "normalized_output_sha256": expected,
            "code_cells": code,
            "samples": samples,
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--operations", type=int, default=4)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if min(args.warmup, args.operations) < 1:
        parser.error("positive warmup and operations required")
    sys.path.insert(0, str(args.src.resolve()))
    import lenspy

    assert Path(lenspy.__file__).resolve().is_relative_to(args.src.resolve())
    upstream = args.upstream.resolve()
    folder, provenance = lab_files(
        upstream,
        "nbconvert_lab",
        ("lab.py", "patches/lenspy.patch", "patches/handwritten.patch", "uv.lock"),
    )
    sys.path.insert(0, str(folder))
    import lab

    assert version("nbconvert") == "7.17.2" and lab.SOURCE_SHA == SOURCE
    provenance.update(
        upstream_commit=SOURCE,
        python=platform.python_version(),
        platform=platform.platform(),
        packages={
            package: version(package)
            for package in ("nbconvert", "nbformat", "fastjsonschema")
        },
        lenspy_tree=git(args.src.resolve().parent, "rev-parse", "HEAD:src/lenspy")
        .decode()
        .strip(),
    )
    source = Path(
        os.environ.get("NBCONVERT_CHECKOUT", upstream.parent / "nbconvert-source")
    )
    with (
        patch.object(lab, "git_bytes", git),
        lab.laboratory(source.resolve()) as replay,
    ):
        fixtures = run(args, replay, provenance)
    output = {
        "provenance": provenance,
        "operations": args.operations,
        "warmup": args.warmup,
        "unit": "ns per observed call path summed within one export",
        "fixtures": fixtures,
    }
    args.output.write_text(
        json.dumps(output, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
