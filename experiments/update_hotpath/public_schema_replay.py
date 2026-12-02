"""Replay relaxed-validator compile reuse with upstream's native NotebookExporter."""

import argparse
import json
import platform
from contextlib import nullcontext
from importlib.metadata import version
from pathlib import Path
from statistics import median
from time import perf_counter_ns
from unittest.mock import patch

import fastjsonschema
from nbconvert.exporters import exporter as exporter_module
from nbconvert.exporters import notebook
from nbconvert.preprocessors import clearoutput

from nbconvert_crossover import invalid_export
from nbconvert_worker import NOTEBOOKS, SOURCE, digest, exporter, git, hashed
from schema_compile import RelaxedCompileReuse, verify_compile_contract


def compare(path, original, order):
    native = clearoutput.ClearOutputPreprocessor
    app, _ = exporter(native)
    expected = digest(app.from_filename(str(path))[0], original)
    # Count compiles once outside timing, after upstream's ordinary warmup.
    with patch.object(fastjsonschema, "compile", wraps=fastjsonschema.compile) as probe:
        assert digest(app.from_filename(str(path))[0], original) == expected
        compiles = probe.call_count
    assert compiles > 0
    cache = RelaxedCompileReuse()

    def measure(lane):
        with cache.activate() if lane == "reuse" else nullcontext():
            start = perf_counter_ns()
            wire, _resources = app.from_filename(str(path))
            elapsed = perf_counter_ns() - start
        assert digest(wire, original) == expected
        return {"lane": lane, "elapsed_ns": elapsed}

    cold = [measure(lane) for lane in order]
    after_cold = cache.report()
    samples = [measure(lane) for lane in (*order, *reversed(order))]
    after_warm = cache.report()
    assert after_cold["misses"] == 1 and after_cold["hits"] == compiles - 1
    assert after_warm["misses"] == 1 and after_warm["fallbacks"] == 0
    assert after_warm["hits"] - after_cold["hits"] == 2 * compiles
    error = invalid_export(native, "public", path)
    assert invalid_export(native, "schema", path) == error
    medians = {
        lane: median(row["elapsed_ns"] for row in samples if row["lane"] == lane)
        for lane in order
    }
    return {
        "normalized_sha256": expected,
        "default_warm_compiles": compiles,
        "empty_cache_pair": cold,
        "after_cold": after_cold,
        "warm_samples": samples,
        "after_warm": after_warm,
        "warm_median_ns": medians,
        "invalid_intermediate": error,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    source = args.upstream.resolve()
    # The installed files and inputs are checked against the pinned upstream
    # Git objects; the rest of the checkout need not be the current working tree.
    modules = {}
    for module in (exporter_module, notebook, clearoutput):
        name = module.__name__.replace(".", "/") + ".py"
        data = git(source, "show", f"{SOURCE}:{name}")
        assert Path(module.__file__).read_bytes().replace(b"\r\n", b"\n") == data
        modules[name] = hashed(data)
    packages = {
        name: version(name)
        for name in (
            "nbconvert",
            "nbformat",
            "fastjsonschema",
            "jsonschema",
            "traitlets",
        )
    }
    assert [packages[name] for name in ("nbconvert", "nbformat", "fastjsonschema")] == [
        "7.17.2",
        "5.10.4",
        "2.22.3",
    ]
    fixtures = {}
    for name, relative, order in zip(
        ("inject", "library"),
        NOTEBOOKS,
        (("default", "reuse"), ("reuse", "default")),
        strict=True,
    ):
        data = git(source, "show", f"{SOURCE}:{relative}")
        path = source / relative
        assert path.read_bytes().replace(b"\r\n", b"\n") == data
        row = compare(path, json.loads(data), order)
        fixtures[name] = dict(path=relative, sha256=hashed(data), **row)
        medians = row["warm_median_ns"]
        print(
            f"{name}: default {medians['default'] / 1e6:.2f} ms, reuse {medians['reuse'] / 1e6:.2f} ms, "
            f"default compiles/export {row['default_warm_compiles']}, reuse counts {row['after_warm']}"
        )
    result = {
        "python": platform.python_version(),
        "platform": platform.platform(),
        "upstream_commit": SOURCE,
        "packages": packages,
        "module_sha256_lf": modules,
        "fixtures": fixtures,
        "schema_checks": verify_compile_contract(),
    }
    args.output.write_text(
        json.dumps(result, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
