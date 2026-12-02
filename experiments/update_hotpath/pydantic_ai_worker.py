"""Repeated ProcessHistory execution on the pinned Pydantic AI integration lab."""

import argparse
import hashlib
import json
import os
import random
import sys
from dataclasses import replace
from importlib.metadata import version
from pathlib import Path
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "application_reuse"))


def closure_cells(fn):
    return dict(zip(fn.__code__.co_freevars, fn.__closure__, strict=True))


def residual(rule, *, drop_empty):
    """Keep the lab implementation; change just its two private, fresh bindings."""
    from lenspy.operations import Update
    from optical import prepare_lenspy

    project = prepare_lenspy(rule, drop_empty=drop_empty)
    transform = closure_cells(project)["transform"].cell_contents
    cells = closure_cells(transform)
    for role in ("request", "response"):
        binding = cells[role]
        update = binding.cell_contents
        assert type(update) is Update and update.backend == "fast"
        binding.cell_contents = update._run
    return project


def batch(fn, iterations, warmup):
    for _ in range(warmup):
        fn()
    start = perf_counter_ns()
    for _ in range(iterations):
        last = fn()
    return {"elapsed_ns": perf_counter_ns() - start, "operations": iterations}, last


def make_agent(project, model):
    from pydantic_ai import Agent
    from pydantic_ai.capabilities import ProcessHistory
    from pydantic_ai.models.function import FunctionModel

    def processor(messages):
        return project(messages)

    return Agent(FunctionModel(model), capabilities=[ProcessHistory(processor)])


def capture(history, project, native):
    """Capture one actual processor input and check what the model and caller saw."""
    from pydantic_ai.messages import ModelMessagesTypeAdapter, ModelResponse, TextPart

    received = []
    kept = []
    at_model = []

    def shape(messages):
        # Ignore the framework's generated timestamps and request/run IDs here.
        # The processor's full serialization and identity are checked separately.
        return [
            (msg.kind, [(p.part_kind, getattr(p, "content", None)) for p in msg.parts])
            for msg in messages
        ]

    def observe(messages):
        received.append(messages)
        wire = ModelMessagesTypeAdapter.dump_json(messages)
        output = project(messages)
        expected = ModelMessagesTypeAdapter.dump_json(native(messages))
        assert ModelMessagesTypeAdapter.dump_json(output) == expected
        assert ModelMessagesTypeAdapter.dump_json(messages) == wire
        kept.append(shape(output))
        return output

    def model(messages, info):
        at_model.append(shape(messages))
        return ModelResponse(parts=[TextPart("acknowledged")])

    original = ModelMessagesTypeAdapter.dump_json(history)
    run = make_agent(observe, model).run_sync("Proceed.", message_history=history)
    assert run.output == "acknowledged" and len(received) == len(kept) == 1
    # Model preparation coalesces neighboring requests (including "Proceed.").
    # The caller-visible history retains the processor's message boundaries.
    provider_shape = []
    for role, parts in kept[0]:
        if role == "request" and provider_shape and provider_shape[-1][0] == "request":
            provider_shape[-1][1].extend(parts)
        else:
            provider_shape.append((role, list(parts)))
    assert at_model == [provider_shape]
    assert shape(run.all_messages()[:-1]) == kept[0]
    assert ModelMessagesTypeAdapter.dump_json(history) == original
    return received[0]


def stage_costs(messages, iterations, warmup):
    """Independent replay controls, each denominator is one complete history."""
    from rewrite import flat_map
    from rules import strip_delta

    all_parts = [message.parts for message in messages]
    projected = [flat_map(parts, strip_delta) for parts in all_parts]
    edits = [
        (message, after)
        for message, after in zip(messages, projected, strict=True)
        if message.parts is not after
    ]

    def visit_parts():
        for parts in all_parts:
            flat_map(parts, strip_delta)

    def rebuild_edited():
        for message, parts in edits:
            replace(message, parts=parts)

    return {
        "all_parts_rule_and_flat_map": batch(visit_parts, iterations, warmup)[0],
        "replace_all_edited_messages": batch(rebuild_edited, iterations, warmup)[0],
    }


def main():
    from lab_replay import lab_files

    parser = argparse.ArgumentParser()
    parser.add_argument("--src", type=Path, required=True)
    parser.add_argument("--upstream", type=Path, required=True)
    parser.add_argument(
        "--lane", choices=("public", "residual", "handwritten", "native"), required=True
    )
    parser.add_argument("--hot-iterations", type=int, required=True)
    parser.add_argument("--operations", type=int, required=True)
    parser.add_argument("--warmup", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    args = parser.parse_args()
    if min(args.hot_iterations, args.operations) < 1 or args.warmup < 0:
        parser.error("timing requires positive iterations and nonnegative warmup")

    os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
    sys.path.insert(0, str(args.src.resolve()))
    scenario, provenance = lab_files(
        args.upstream.resolve(),
        "pydantic_ai_lab",
        (
            "manual.py",
            "optical.py",
            "rewrite.py",
            "rules.py",
            "native.py",
            "upstream_fixture.py",
            "provenance.json",
            "uv.lock",
        ),
    )
    sys.path.insert(0, str(scenario))
    from history_checks import check_callbacks, check_fixed_policy
    from manual import prepare_manual
    from native import prepare_native
    from optical import prepare_lenspy
    from pydantic_ai import (
        ModelRequest,
        ModelResponse,
        ModelSettingsDeltaPart,
        TextPart,
        messages,
        models,
    )
    from pydantic_ai.messages import ModelMessagesTypeAdapter
    from rules import strip_delta
    from upstream_fixture import _history

    receipt = json.loads((scenario / "provenance.json").read_text(encoding="utf-8"))
    hashes = receipt["git_blob_sha256"]
    for module, name in [(models, "models/__init__.py"), (messages, "messages.py")]:
        digest = hashlib.sha256(
            Path(module.__file__).read_bytes().replace(b"\r\n", b"\n")
        ).hexdigest()
        assert digest == hashes["pydantic_ai_slim/pydantic_ai/" + name]
    packages = {
        package: version(package)
        for package in ("pydantic-ai-slim", "pydantic", "pydantic_core")
    }
    assert packages == {name: receipt["dependencies"][name] for name in packages}
    provenance.update(
        pydantic_ai_commit=receipt["commit"], packages=packages, python=sys.version
    )

    generic = {
        "public": prepare_lenspy,
        "residual": residual,
        "handwritten": prepare_manual,
    }
    native = prepare_native()
    project = (
        native
        if args.lane == "native"
        else generic[args.lane](strip_delta, drop_empty=False)
    )
    fixture = _history()
    clean = native(fixture)
    # The integration lab's 72-message length sensitivity reuses objects across turns.
    long = [msg for i in range(24) for msg in (fixture if i % 4 == 0 else clean)]
    inputs = {"": fixture, "_noop": clean, "_long": long}
    snapshots = {
        name: ModelMessagesTypeAdapter.dump_json(data) for name, data in inputs.items()
    }
    check_fixed_policy(project, native, fixture)
    if args.lane in generic:
        check_callbacks(generic[args.lane])

    def model(messages, info):
        return ModelResponse(parts=[TextPart("acknowledged")])

    retained = make_agent(project, model)
    counters = {}
    timed = {}
    captured = {}
    for name, history in inputs.items():
        packet = capture(history, project, native)
        captured[name] = packet
        edited = sum(
            any(isinstance(p, ModelSettingsDeltaPart) for p in m.parts) for m in packet
        )
        counters[name or "fixture"] = {
            "messages": len(packet),
            "requests": sum(isinstance(m, ModelRequest) for m in packet),
            "parts": sum(len(m.parts) for m in packet),
            "deltas": sum(
                isinstance(p, ModelSettingsDeltaPart) for m in packet for p in m.parts
            ),
            "rebuilt_messages": edited,
        }
        timed["hot" + name] = (
            lambda packet=packet: project(packet),
            args.hot_iterations,
        )
        timed["e2e" + name] = (
            lambda history=history: (
                retained.run_sync("Proceed.", message_history=history).output
            ),
            args.operations,
        )
    assert [counters[key]["deltas"] for key in ("fixture", "_noop", "_long")] == [
        2,
        0,
        12,
    ]

    order = list(timed)
    random.Random(args.seed).shuffle(order)
    timings = {}
    for name in order:
        fn, count = timed[name]
        timings[name], last = batch(fn, count, args.warmup)
        if name.startswith("e2e"):
            assert last == "acknowledged"
        else:
            packet = captured[name.removeprefix("hot")]
            assert ModelMessagesTypeAdapter.dump_json(
                last
            ) == ModelMessagesTypeAdapter.dump_json(native(packet))
    assert all(
        ModelMessagesTypeAdapter.dump_json(data) == snapshots[name]
        for name, data in inputs.items()
    )
    print(
        json.dumps(
            {
                "timings": timings,
                "checks": {
                    "input": counters,
                    "output": "acknowledged",
                    "fixed_policy_oracle": True,
                },
                "provenance": provenance,
                "diagnostics": {
                    "generic_callback_contracts": args.lane in generic,
                    "timing_order": order,
                    "fixture_stage_controls": stage_costs(
                        captured[""], args.hot_iterations, args.warmup
                    ),
                },
            }
        )
    )


if __name__ == "__main__":
    main()
