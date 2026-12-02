"""Untimed differential contracts for the Pydantic AI projection workload."""

from dataclasses import fields, replace

from pydantic_ai.messages import (
    ModelMessagesTypeAdapter,
    ModelRequest,
    ModelResponse,
    ModelSettingsDeltaPart,
    TextPart,
    ToolCallPart,
    ToolReturnPart,
)


def check_fixed_policy(project, native, fixture):
    """Value, identity and retention contracts for the fixed keep-empty policy."""
    call = ToolCallPart("lookup", {}, tool_call_id="t")
    returned = ToolReturnPart("lookup", "answer", tool_call_id="t")
    delta = ModelSettingsDeltaPart(settings={})
    cases = [
        [],
        fixture,
        [ModelRequest(parts=[delta]), ModelResponse(parts=[])],
        [
            ModelResponse(parts=(TextPart("looking"), call)),
            ModelRequest(parts=(returned, delta)),
        ],
    ]
    for original in cases:
        wire = ModelMessagesTypeAdapter.dump_json(original)
        expected = native(original)
        actual = project(original)
        assert ModelMessagesTypeAdapter.dump_json(
            actual
        ) == ModelMessagesTypeAdapter.dump_json(expected)
        assert (actual is original) == (expected is original)
        for before, after, reference in zip(original, actual, expected, strict=True):
            assert (after is before) == (reference is before)
            assert (after.parts is before.parts) == (reference.parts is before.parts)
            assert all(
                x is y for x, y in zip(after.parts, reference.parts, strict=True)
            )
            for field in fields(before):
                if field.name != "parts":
                    assert getattr(after, field.name) is getattr(before, field.name)
        assert project(actual) is actual
        assert ModelMessagesTypeAdapter.dump_json(original) == wire


def check_callbacks(prepare):
    """The generic arms must also preserve observable effects for arbitrary rules."""
    call = ToolCallPart("lookup", {}, tool_call_id="t")
    returned = ToolReturnPart("lookup", "answer", tool_call_id="t")
    first, last = TextPart("first"), TextPart("last")
    original = [
        ModelResponse(parts=(first, call, last)),
        ModelRequest(parts=[returned]),
    ]
    wire = ModelMessagesTypeAdapter.dump_json(original)
    equal_copy = replace(first)
    order = []

    def edit(part):
        order.append(part)
        if part is first:
            return [equal_copy, equal_copy]
        if part is last:
            return None
        return [part]

    result = prepare(edit, drop_empty=False)(original)
    assert all(
        x is y for x, y in zip(order, [first, call, last, returned], strict=True)
    )
    assert result[0] is not original[0] and result[1] is original[1]
    assert all(
        x is y
        for x, y in zip(result[0].parts, [equal_copy, equal_copy, call], strict=True)
    )
    assert result[1].parts[0] is returned
    exposed = []
    sentinel = LookupError("stop at tool call")

    def stop(part):
        exposed.append(part)
        if part is call:
            raise sentinel
        return None

    try:
        prepare(stop, drop_empty=False)(original)
    except LookupError as error:
        assert error is sentinel
    else:
        raise AssertionError("expected the callback failure")
    assert len(exposed) == 2 and exposed[0] is first and exposed[1] is call
    assert ModelMessagesTypeAdapter.dump_json(original) == wire
