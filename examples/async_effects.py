"""Run from an installed checkout with python examples/async_effects.py."""

import asyncio
from dataclasses import dataclass

from lenspy import (
    Err,
    Invalid,
    MissingStructure,
    Ok,
    Result,
    Segment,
    Valid,
    Validated,
    ValidationFailure,
    ValidationRejected,
    dataclass_field,
    each_list,
    edit_with_async,
    field,
    item,
    patch_async,
)


async def check_count(count: int) -> Result[int]:
    await asyncio.sleep(0)
    if count < 0:
        return Err(ValidationFailure("计数必须非负", code="negative_count"))
    return Ok(count + 1)


async def validate_count(count: int) -> Validated[int]:
    outcome = await check_count(count)
    if isinstance(outcome, Err):
        return Invalid((outcome.error,))
    return Valid(outcome.value)


@dataclass(frozen=True)
class Window:
    lower: int
    upper: int

    def __post_init__(self) -> None:
        if self.upper - self.lower != 10:
            raise ValidationRejected(ValidationFailure("窗口宽度必须为 10"))


async def move_bound(value: int) -> int:
    await asyncio.sleep(0)
    return value + 10


async def main() -> None:
    counts = each_list(dict[str, int]) >> item("count", int)
    first = counts.modify_result_async(check_count)
    all_issues = counts.modify_validated_async(validate_count)
    source = [{"count": 1}, {"count": -1}, {}]

    issue = ValidationFailure(
        "计数必须非负",
        (Segment("index", 1), Segment("key", "count")),
        "negative_count",
    )
    missing = MissingStructure((Segment("index", 2), Segment("key", "count")))
    assert await first(source) == Err(issue)
    assert await all_issues(source) == Invalid((issue, missing))
    assert await all_issues([{"count": 1}]) == Valid([{"count": 2}])
    assert source == [{"count": 1}, {"count": -1}, {}]

    # Both awaited replacements must be present before validating the window.
    lower = field(dataclass_field(Window, "lower", int))
    upper = field(dataclass_field(Window, "upper", int))
    move = patch_async(
        edit_with_async(lower, move_bound),
        edit_with_async(upper, move_bound),
    )
    window = Window(1, 11)
    assert move.compile() is move
    assert await move(window) == Valid(Window(11, 21))
    assert window == Window(1, 11)


if __name__ == "__main__":
    asyncio.run(main())
