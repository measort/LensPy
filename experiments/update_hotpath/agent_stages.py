"""Trace nested wall-clock boundaries on the same offline Agent.run_sync request."""

import argparse
import json
import os
import platform
import sys
from contextlib import contextmanager
from functools import wraps
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from threading import get_ident
from time import perf_counter_ns
from unittest.mock import patch

from pydantic_ai_worker import capture, make_agent


def main():
    from lab_replay import lab_files

    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("src", "upstream", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--operations", type=int, default=24)
    parser.add_argument("--warmup", type=int, default=4)
    args = parser.parse_args()
    if min(args.operations, args.warmup) < 1:
        parser.error("positive operations and warmup required")
    os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
    folder, provenance = lab_files(
        args.upstream.resolve(),
        "pydantic_ai_lab",
        (
            "optical.py",
            "rules.py",
            "rewrite.py",
            "native.py",
            "upstream_fixture.py",
            "uv.lock",
        ),
    )
    sys.path[:0] = [str(args.src.resolve()), str(folder)]
    from native import prepare_native
    from optical import prepare_lenspy
    from pydantic_ai import ModelResponse, TextPart
    from pydantic_ai.capabilities import ProcessHistory
    from pydantic_ai.messages import ModelMessagesTypeAdapter
    from pydantic_ai.models.function import FunctionModel
    from rules import strip_delta
    from upstream_fixture import _history

    assert (
        Path(sys.modules["lenspy"].__file__).resolve().parent
        == args.src.resolve() / "lenspy"
    )

    def digest(path):
        return sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()

    provenance.update(
        python=sys.version,
        platform=platform.platform(),
        packages={
            p: version(p) for p in ("pydantic-ai-slim", "pydantic", "pydantic-core")
        },
        lenspy_sha256_lf={
            p.name: digest(p) for p in (args.src / "lenspy").glob("*.py")
        },
        harness_sha256_lf={
            p.name: digest(p)
            for p in (Path(__file__), Path(sys.modules["pydantic_ai_worker"].__file__))
        },
    )
    assert provenance["packages"]["pydantic-ai-slim"] == "2.77.0"
    project = prepare_lenspy(strip_delta, drop_empty=False)
    native = prepare_native()
    fixture = _history()
    clean = native(fixture)
    mixed = [msg for i in range(24) for msg in (fixture if i % 4 == 0 else clean)]
    caller = get_ident()
    events = {}

    @contextmanager
    def span(label):
        start = perf_counter_ns()
        yield
        end = perf_counter_ns()
        assert label not in events
        events[label] = (start, end, get_ident() == caller)

    def wrap_await(method):
        @wraps(method)
        async def observed(*args, **kwargs):
            with span(method.__qualname__):
                return await method(*args, **kwargs)

        return observed

    def processor(messages):
        with span("prepared_history_projection"):
            return project(messages)

    def provider(messages, info):
        with span("local_model_callback"):
            return ModelResponse(parts=[TextPart("acknowledged")])

    agent = make_agent(processor, provider)
    cases = {}
    for name, history in (("fixture", fixture), ("noop", clean), ("mixed", mixed)):
        wire = ModelMessagesTypeAdapter.dump_json(history)
        packet = capture(history, project, native)
        rows = []
        with (
            patch.object(
                ProcessHistory,
                "before_model_request",
                wrap_await(ProcessHistory.before_model_request),
            ),
            patch.object(FunctionModel, "request", wrap_await(FunctionModel.request)),
        ):
            for i in range(args.operations + args.warmup):
                events.clear()
                with span("Agent.run_sync"):
                    result = agent.run_sync("Proceed.", message_history=history)
                assert result.output == "acknowledged"
                origin, finish, _ = events["Agent.run_sync"]
                for parent, child in (
                    (
                        "ProcessHistory.before_model_request",
                        "prepared_history_projection",
                    ),
                    ("FunctionModel.request", "local_model_callback"),
                ):
                    a, b, on_caller = events[parent]
                    c, d, callback_on_caller = events[child]
                    assert (
                        origin <= a <= c <= d <= b <= finish
                        and on_caller
                        and not callback_on_caller
                    )
                if i >= args.warmup:
                    rows.append(
                        {
                            label: {
                                "start_offset_ns": a - origin,
                                "elapsed_ns": b - a,
                                "on_caller_thread": thread,
                            }
                            for label, (a, b, thread) in events.items()
                        }
                    )
        assert ModelMessagesTypeAdapter.dump_json(history) == wire
        cases[name] = {"processor_messages": len(packet), "samples": rows}
    report = {
        "provenance": provenance,
        "warmup_per_case": args.warmup,
        "cases": cases,
        "method": "One retained public Update processor and Agent. Five nested or disjoint inclusive wall spans per request. Hooks include awaited dispatch, scheduler and observer overhead.",
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8", newline="\n"
    )


if __name__ == "__main__":
    main()
