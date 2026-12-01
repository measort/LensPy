"""Reuse one described operation in an ordinary async application."""

import asyncio

from lenspy import each_list, item


async def increment(value: int) -> int:
    # Replace this scheduling point with an application-owned async API call.
    await asyncio.sleep(0)
    return value + 1


async def main() -> None:
    counts = each_list(dict[str, int]) >> item("count", int)
    update = counts.modify_async(increment)
    source = [{"count": 1}, {"count": 2}]
    changed = await update(source)
    assert changed == [{"count": 2}, {"count": 3}]
    assert source == [{"count": 1}, {"count": 2}]
    assert update.compile() is update
    print(update)
    print(changed)

    # A separate invocation has independent execution state.
    task = asyncio.create_task(update([{"count": 10}]))
    assert await task == [{"count": 11}]


if __name__ == "__main__":
    asyncio.run(main())
