"""Run a pinned patched nbconvert NotebookExporter on two complete upstream notebooks."""

import importlib.util
import json
import os
import subprocess
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from lab_replay import git, hashed, lab_files, options, replay


SOURCE = "3793bf8574408dc6c38266b8c9a80be015285386"
MODULE = "nbconvert/preprocessors/clearoutput.py"
NOTEBOOKS = (
    "tests/exporters/files/notebook_inject.ipynb",
    "docs/source/nbconvert_library.ipynb",
)


def main():
    args = options()
    import nbconvert.preprocessors as preprocessors
    from nbconvert import NotebookExporter
    from nbconvert.preprocessors import clearoutput
    from traitlets.config import Config

    lab, checks = lab_files(
        args.upstream, "nbconvert_lab", ("patches/lenspy.patch", "uv.lock")
    )
    source = Path(
        os.environ.get("NBCONVERT_CHECKOUT", args.upstream.parent / "nbconvert-source")
    ).resolve()
    if version("nbconvert") != "7.17.2":
        raise ValueError("expected the integration lab's nbconvert 7.17.2 environment")
    checks.update(upstream_commit=SOURCE, package=version("nbconvert"))
    with TemporaryDirectory() as temp:
        directory = Path(temp)
        checks["upstream_files"] = {}
        for name in (MODULE, "pyproject.toml", *NOTEBOOKS):
            data = git(source, "show", f"{SOURCE}:{name}")
            dest = directory / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
            checks["upstream_files"][name] = hashed(data)
        if (
            Path(clearoutput.__file__).read_bytes().replace(b"\r\n", b"\n")
            != (directory / MODULE).read_bytes()
        ):
            raise ValueError(
                "installed nbconvert preprocessor differs from pinned upstream"
            )
        subprocess.run(
            ["git", "apply", "--whitespace=error", str(lab / "patches/lenspy.patch")],
            cwd=directory,
            check=True,
        )
        spec = importlib.util.spec_from_file_location(
            "nbconvert.preprocessors._lenspy_clear", directory / MODULE
        )
        modified = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(modified)
        checks["patched_preprocessor"] = hashed(
            (directory / MODULE).read_bytes().replace(b"\r\n", b"\n")
        )
        paths = [directory / name for name in NOTEBOOKS]
        originals = [json.loads(p.read_bytes()) for p in paths]
        checks["notebooks"] = [
            {
                "cells": len(d["cells"]),
                "code": sum(c["cell_type"] == "code" for c in d["cells"]),
                "outputs_before": sum(len(c.get("outputs", [])) for c in d["cells"]),
            }
            for d in originals
        ]

        def prepare():
            cfg = Config()
            cfg.ClearOutputPreprocessor.enabled = True
            exporter = NotebookExporter(config=cfg)
            clear = next(
                p
                for p in exporter._preprocessors
                if isinstance(p, preprocessors.ClearOutputPreprocessor)
            )
            if not clear.enabled:
                raise AssertionError("clear-output filter was not enabled")
            return exporter, clear

        def run(app, i):
            path = paths[i % len(paths)]
            output, _ = app[0].from_filename(str(path))
            return output

        def digest(output, i):
            doc = json.loads(output)
            for cell, orig in zip(
                doc["cells"], originals[i % len(paths)]["cells"], strict=True
            ):
                if (
                    "id" not in orig
                ):  # nbformat can generate a random ID for an old cell.
                    cell.pop("id", None)
                if cell["cell_type"] == "code" and (
                    cell["outputs"] or cell["execution_count"] is not None
                ):
                    raise AssertionError("clear-output missed a code cell")
            return hashed(json.dumps(doc, ensure_ascii=False, sort_keys=True).encode())

        native = prepare()
        expected = [digest(run(native, i), i) for i in range(len(paths))]

        def verify(output, i):
            value = digest(output, i)
            if value != expected[i % len(paths)]:
                raise AssertionError("converted notebook differs from native output")
            return value

        # The upstream configurable exporter looks up this class by dotted name.
        # Use the applied module in that slot, preserving its ordinary pipeline.
        with patch.object(
            preprocessors, "ClearOutputPreprocessor", modified.ClearOutputPreprocessor
        ):
            sample = prepare()
            if not isinstance(sample[1], modified.ClearOutputPreprocessor):
                raise AssertionError(
                    "the exporter did not instantiate the applied patch"
                )
            for i in range(len(paths)):
                verify(run(sample, i), i)
            del sample
            checks["native_output_sha256"] = expected
            replay(
                args,
                prepare,
                run,
                verify,
                lambda app: {"clear_update": app[1]._clear},
                checks,
            )


if __name__ == "__main__":
    main()
