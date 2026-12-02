"""Verify the two saved application measurements using Git and the standard library."""

import hashlib
import json
import re
from pathlib import Path

import paired


HERE = Path(__file__).resolve().parent
PR15 = "ab82b2ce9d77147d140dbac044c459b269ebc891"


def dataset(name):
    return json.loads((HERE / "results" / (name + "-windows.json")).read_bytes())


def sha256_lf(data):
    return hashlib.sha256(data.replace(b"\r\n", b"\n")).hexdigest()


def git(*args):
    return paired.display_reuse.git(paired.ROOT, *args)


def check_sources(report, worker):
    revision = paired.display_reuse.MAIN
    tree = git("rev-parse", f"{revision}:src/lenspy").decode().strip()
    assert report["lenspy"] == {"commit": revision, "package_git_tree": tree}
    harness = report["harness"]
    measured = harness["checkout_head"]
    assert re.fullmatch(r"[0-9a-f]{40}", measured)
    git("merge-base", "--is-ancestor", measured, "HEAD")
    current = paired.harness_receipt(worker)["sha256_lf"]
    assert harness["sha256_lf"] == current, "recorded and checked-out harness differ"
    for path, digest in current.items():
        blob = git("show", f"{measured}:{path}")
        assert sha256_lf(blob) == digest, path


def notebook(arm, old, settings):
    prov = arm["provenance"]
    assert prov["upstream_commit"] == old["upstream_commit"]
    assert prov["nbconvert"] == old["package"]
    for i, name in enumerate(("inject", "library")):
        fixture = prov[name]
        assert fixture["sha256"] == old["upstream_files"][fixture["path"]]
        assert fixture["cells"] == old["notebooks"][i]["cells"]
        assert fixture["code"] == old["notebooks"][i]["code"] == 13
        assert (fixture["changed"], fixture["noop"]) == ((12, 1), (0, 13))[i]
        assert (
            arm["checks"][name + "_normalized_sha256"] == old["native_output_sha256"][i]
        )
    counts = {}
    for name, size in (
        ("changed", prov["inject"]["changed"]),
        ("noop", prov["library"]["noop"]),
    ):
        assert size > 0
        counts["hot_" + name] = size * max(1, settings["hot_iterations"] // size)
    return {
        **counts,
        "e2e_inject": settings["operations"],
        "e2e_library": settings["operations"],
    }


def history(arm, old, settings):
    prov, checks = arm["provenance"], arm["checks"]
    assert prov["pydantic_ai_commit"] == old["upstream_commit"]
    assert prov["packages"]["pydantic-ai-slim"] == old["package"]
    assert checks["output"] == "acknowledged" and checks["fixed_policy_oracle"] is True
    for shape, length, deltas in (
        ("fixture", 4, 2),
        ("_noop", 4, 0),
        ("_long", 50, 12),
    ):
        observed = checks["input"][shape]
        assert (observed["messages"], observed["deltas"]) == (length, deltas)
    return {
        phase + shape: settings["operations" if phase == "e2e" else "hot_iterations"]
        for shape in ("", "_noop", "_long")
        for phase in ("hot", "e2e")
    }


def audit(name, worker, required_lanes, check_shape):
    filename = name + "-windows.json"
    report = dataset(name)
    check_sources(report, HERE / worker)
    previous = json.loads(
        git("show", f"{PR15}:experiments/application_reuse/results/{filename}")
    )
    old = previous["timing_pairs"][0]["arms"]["main"]["checks"]
    settings, blocks = report["settings"], report["blocks"]
    lanes = settings["lanes"]
    assert lanes == required_lanes
    assert (
        settings["blocks"] == len(blocks) >= len(lanes)
        and len(blocks) % len(lanes) == 0
    )
    orders = [block["order"] for block in blocks]
    assert orders == paired.schedule(lanes, len(blocks), settings["seed"])
    for start in range(0, len(orders), len(lanes)):
        for column in zip(*orders[start : start + len(lanes)], strict=True):
            assert sorted(column) == sorted(lanes)
    first = blocks[0]["arms"][lanes[0]]
    prov = first["provenance"]
    assert prov["integration_commit"] == old["integration_commit"]
    packages = report["runtime"]["packages"]
    if name == "nbconvert":
        assert all(packages[pkg] == prov[pkg] for pkg in ("nbconvert", "nbformat"))
    else:
        assert report["runtime"]["python"] == prov["python"]
        assert all(
            packages[pkg] == version for pkg, version in prov["packages"].items()
        )
    shared = set(old["lab_sha256_lf"]) - {"tests/test_process_history.py"}
    for path in shared:
        assert prov["lab_sha256_lf"][path] == old["lab_sha256_lf"][path], path
    counts = check_shape(first, old, settings)
    for i, block in enumerate(blocks):
        arms = block["arms"]
        assert block["seed"] == settings["seed"] + i and list(arms) == block["order"]
        paired.validate_block(arms)
        for lane, arm in arms.items():
            assert arm["checks"] == first["checks"] and arm["provenance"] == prov
            assert paired.counts(arm) == counts
            rows = list(arm["timings"].values())
            diagnostics = arm["diagnostics"]
            if name == "nbconvert" and lane == "public":
                for shape in ("changed", "noop"):
                    stages = diagnostics[shape]
                    assert stages.keys() == {"get", "callback", "put", "identity_call"}
                    assert all(
                        s["operations"] == counts["hot_" + shape]
                        for s in stages.values()
                    )
                    rows.extend(stages.values())
            if name == "pydantic-ai":
                assert diagnostics["generic_callback_contracts"] is (lane != "native")
                assert diagnostics["timing_order"] == list(arm["timings"])
                stages = diagnostics["fixture_stage_controls"]
                assert stages.keys() == {
                    "all_parts_rule_and_flat_map",
                    "replace_all_edited_messages",
                }
                assert all(s["operations"] == counts["hot"] for s in stages.values())
                rows.extend(stages.values())
            for row in rows:
                assert type(row["elapsed_ns"]) is int and row["elapsed_ns"] > 0
    assert report["summary"] == paired.summarize(blocks, lanes), (
        "summary differs from raw samples"
    )
    print(
        f"{name}: verified {len(blocks)} blocks, {len(lanes)} lanes and {len(counts)} metrics"
    )
    return report


def audit_notebook_stages(main):
    raw = dataset("nbconvert-stages")
    reference = main["blocks"][0]["arms"]["public"]
    prov = raw["provenance"]
    assert prov["lenspy_tree"] == main["lenspy"]["package_git_tree"]
    assert prov["lab_sha256_lf"] == reference["provenance"]["lab_sha256_lf"]
    assert prov["optimistic_validation"] is False and len(prov["preprocessors"]) == 11
    for name in ("inject", "library"):
        fixture = raw["fixtures"][name]
        assert fixture["sha256"] == reference["provenance"][name]["sha256"]
        assert (
            fixture["normalized_output_sha256"]
            == reference["checks"][name + "_normalized_sha256"]
        )
        assert len(fixture["samples"]) == raw["operations"] > 0
        for rows in fixture["samples"]:
            assert (
                rows["export/preprocess/public_update"]["calls"]
                == fixture["code_cells"]
                == 13
            )
            compiler = (
                "export/preprocess/post_filter_validation/get_validator/compile_schema"
            )
            assert (
                rows[compiler]["calls"]
                == rows["export/preprocess/post_filter_validation"]["calls"]
                == 11
            )
            for path, span in rows.items():
                children = (s for p, s in rows.items() if p.rpartition("/")[0] == path)
                assert span["calls"] > 0 and span["self_ns"] >= 0
                assert span["inclusive_ns"] == span["self_ns"] + sum(
                    s["inclusive_ns"] for s in children
                )
    print("nbconvert stage counts, nested durations and output digests verified")


def audit_history_stages(main):
    raw = dataset("pydantic-ai-stages")
    prov = raw["provenance"]
    reference = main["blocks"][0]["arms"]["public"]["provenance"]
    for path, digest in prov["lab_sha256_lf"].items():
        assert digest == reference["lab_sha256_lf"][path]
    assert prov["harness_sha256_lf"] == {
        f: sha256_lf((HERE / f).read_bytes())
        for f in ("agent_stages.py", "pydantic_ai_worker.py")
    }
    tree = main["lenspy"]["package_git_tree"]
    files = git("ls-tree", "--name-only", tree).decode().splitlines()
    assert prov["lenspy_sha256_lf"] == {
        f: sha256_lf(git("show", f"{tree}:{f}")) for f in files if f.endswith(".py")
    }
    for name, size in (("fixture", 4), ("noop", 4), ("mixed", 50)):
        case = raw["cases"][name]
        assert case["processor_messages"] == size and case["samples"]
        for rows in case["samples"]:
            total = rows["Agent.run_sync"]
            assert total["start_offset_ns"] == 0 and total["on_caller_thread"]
            for parent, child in (
                ("ProcessHistory.before_model_request", "prepared_history_projection"),
                ("FunctionModel.request", "local_model_callback"),
            ):
                outer, inner = rows[parent], rows[child]
                assert outer["on_caller_thread"] and not inner["on_caller_thread"]
                begin, end = outer["start_offset_ns"], inner["start_offset_ns"]
                assert 0 <= begin <= end and inner["elapsed_ns"] > 0
                assert (
                    end + inner["elapsed_ns"]
                    <= begin + outer["elapsed_ns"]
                    <= total["elapsed_ns"]
                )
    print(
        "Pydantic AI stage source receipts, input shapes and nested thread spans verified"
    )


def audit_crossover(main):
    import nbconvert_crossover as cross

    raw = dataset("nbconvert-crossover")
    assert raw["lenspy"] == main["lenspy"]
    measured = raw["harness_commit"]
    assert re.fullmatch(r"[0-9a-f]{40}", measured)
    git("merge-base", "--is-ancestor", measured, "HEAD")
    names = (
        "nbconvert_crossover.py",
        "schema_compile.py",
        "nbconvert_worker.py",
        "paired.py",
    )
    assert set(raw["harness_sha256_lf"]) == set(names)
    for name in names:
        path = HERE / name
        blob = git("show", f"{measured}:{path.relative_to(paired.ROOT).as_posix()}")
        assert (
            sha256_lf(blob)
            == sha256_lf(path.read_bytes())
            == raw["harness_sha256_lf"][name]
        )
    lanes, blocks = raw["lanes"], raw["blocks"]
    assert lanes == cross.LANES and len(blocks) == 15
    assert [row["order"] for row in blocks] == paired.schedule(
        lanes, len(blocks), raw["seed"]
    )
    reference = main["blocks"][0]["arms"]["public"]
    for i, row in enumerate(blocks):
        assert (
            row["provenance"]["lab_sha256_lf"]
            == reference["provenance"]["lab_sha256_lf"]
        )
        for name in ("inject", "library"):
            fixture = row["fixtures"][name]
            assert (
                fixture["normalized_sha256"]
                == reference["checks"][name + "_normalized_sha256"]
            )
            assert fixture["cache_cold_export_ns"] > 0
            order, times = zip(*fixture["samples"], strict=True)
            assert list(order) == row["order"] + row["order"][::-1] and min(times) > 0
            cache = fixture["cache"]
            assert cache["entries"] == cache["misses"] == 1 and cache["hits"] > 0
            assert (
                cache["calls"] == cache["hits"] + cache["misses"] + cache["fallbacks"]
            )
            assert (
                cache["snapshot_bytes"] == {4: 10563, 5: 10862}[cache["schema_minor"]]
            )
            assert (
                cache["generated_functions"] > 0
                and cache["shallow_generated_code_bytes"] > 0
            )
            if i == 0:
                failure, path, message, visited = fixture["invalid_intermediate"]
                assert (
                    failure
                    and isinstance(path, list)
                    and message
                    and visited == ["corrupt"]
                )
    checks = blocks[0]["fixtures"]["schema_checks"]
    assert checks["valid"] == 2 and checks["invalid"] == 3
    assert checks["same_warnings_errors_and_input"] and checks["distinct_wrappers"]
    assert checks["mutation_order_and_options_fall_back"]
    assert raw["summary"] == cross.summarize(blocks)
    print(
        "same-exporter balanced crossover, cold cache fills and warm-only estimates verified"
    )


def audit_linux():
    from statistics import median

    windows = json.loads(
        (HERE / "results/nbconvert-crossover-windows.json").read_bytes()
    )
    linux = json.loads((HERE / "results/public-schema-linux.json").read_bytes())
    for name, fixture in linux["fixtures"].items():
        witness = windows["blocks"][0]["fixtures"][name]
        assert fixture["normalized_sha256"] == witness["normalized_sha256"]
        assert fixture["invalid_intermediate"] == witness["invalid_intermediate"]
        assert fixture["default_warm_compiles"] == 11
        assert (
            fixture["after_warm"]["hits"] == 32 and fixture["after_warm"]["misses"] == 1
        )
        for lane, estimate in fixture["warm_median_ns"].items():
            samples = [
                s["elapsed_ns"] for s in fixture["warm_samples"] if s["lane"] == lane
            ]
            assert len(samples) == 2 and median(samples) == estimate
    print("archived Linux native exports match Windows outputs and error boundaries")


if __name__ == "__main__":
    notebook_data = audit(
        "nbconvert",
        "nbconvert_worker.py",
        ["public", "residual", "matched", "handwritten"],
        notebook,
    )
    history_data = audit(
        "pydantic-ai",
        "pydantic_ai_worker.py",
        ["public", "residual", "handwritten", "native"],
        history,
    )
    audit_notebook_stages(notebook_data)
    audit_history_stages(history_data)
    audit_crossover(notebook_data)
    audit_linux()
