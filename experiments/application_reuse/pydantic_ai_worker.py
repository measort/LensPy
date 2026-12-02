"""Run the existing Pydantic AI history projection through Agent.run_sync."""

import os
import sys
from importlib.metadata import version

from lab_replay import lab_files, options, replay


def main():
    args = options()
    os.environ["PYDANTIC_AI_NO_BANNER"] = "1"
    folder, checks = lab_files(
        args.upstream,
        "pydantic_ai_lab",
        (
            "optical.py",
            "native.py",
            "rewrite.py",
            "rules.py",
            "upstream_fixture.py",
            "tests/test_process_history.py",
            "uv.lock",
        ),
    )
    sys.path.insert(0, str(folder))
    from native import prepare_native
    from optical import prepare_lenspy
    from pydantic_ai import Agent, ModelResponse, ModelSettingsDeltaPart, TextPart
    from pydantic_ai.capabilities import ProcessHistory
    from pydantic_ai.messages import ModelMessagesTypeAdapter
    from pydantic_ai.models.function import FunctionModel
    from rules import strip_delta
    from upstream_fixture import _history

    if version("pydantic-ai-slim") != "2.77.0":
        raise ValueError(
            "expected the integration lab's Pydantic AI 2.77.0 environment"
        )
    history = _history()
    original = ModelMessagesTypeAdapter.dump_json(history)
    assert (
        sum(isinstance(p, ModelSettingsDeltaPart) for m in history for p in m.parts)
        == 2
    )
    # Check complete message contents against the existing native projection.
    # This setup probe finishes before either instrumentation or timing starts.
    native_json = ModelMessagesTypeAdapter.dump_json(prepare_native()(history))
    if (
        ModelMessagesTypeAdapter.dump_json(
            prepare_lenspy(strip_delta, drop_empty=False)(history)
        )
        != native_json
    ):
        raise AssertionError("LensPy projection differs from native message contents")

    def model(messages, info):
        # This is the lab's offline provider and actual ProcessHistory contract.
        if any(
            isinstance(p, ModelSettingsDeltaPart) for m in messages for p in m.parts
        ):
            raise AssertionError("a settings delta reached local inference")
        return ModelResponse(parts=[TextPart("acknowledged")])

    def prepare():
        project = prepare_lenspy(strip_delta, drop_empty=False)

        def processor(messages):
            if not any(
                isinstance(p, ModelSettingsDeltaPart) for m in messages for p in m.parts
            ):
                raise AssertionError(
                    "settings deltas never reached the history processor"
                )
            return project(messages)

        agent = Agent(FunctionModel(model), capabilities=[ProcessHistory(processor)])
        return agent, processor

    def run(app, index):
        return app[0].run_sync("Proceed.", message_history=history).output

    def verify(output, index):
        if (
            output != "acknowledged"
            or ModelMessagesTypeAdapter.dump_json(history) != original
        ):
            raise AssertionError("response or original history changed")
        return {"output": output, "unmodified_source": True, "input_settings_deltas": 2}

    checks.update(
        upstream_commit="435f94ca8864c5d7dea257b130b10744a64bf3ab",
        package=version("pydantic-ai-slim"),
        projection_equals_native=True,
    )
    replay(
        args, prepare, run, verify, lambda app: {"history_processor": app[1]}, checks
    )


if __name__ == "__main__":
    main()
