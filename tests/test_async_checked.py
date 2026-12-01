"""Async checked optics: short circuit, accumulation, paths and cancellation."""

from __future__ import annotations

import asyncio
import unittest
from contextlib import asynccontextmanager

from lenspy import (
    AsyncCheckedUpdate, Err, Hit, Invalid, Miss, MissingStructure, NonMatch,
    Ok, Segment, Valid, ValidationFailure, ValidationRejected, custom_traversal,
    each_list, item, prism,
)


class AsyncCheckedTests(unittest.IsolatedAsyncioTestCase):
    async def test_result_short_circuits_both_backends(self):
        for backend in ("fast", "reference"):
            seen = []
            async def check(value):
                seen.append(value)
                return Err(ValidationFailure("blocked")) if value == 2 else Ok(value + 1)
            optic = each_list(dict[str, int]) >> item("n", int)
            op = optic.modify_result_async(check, backend=backend)
            self.assertIsInstance(op, AsyncCheckedUpdate)
            self.assertIs(op.compile(), op)
            pending = op([{"n": 1}, {"n": 2}, {"n": 3}])
            self.assertEqual(seen, [])
            self.assertEqual(await pending, Err(ValidationFailure(
                "blocked", (Segment("index", 1), Segment("key", "n"))
            )))
            self.assertEqual(seen, [1, 2])

    async def test_fast_and_reference_validated_accumulate_paths_in_order(self):
        source = [{"n": 1}, {"n": 2}, {}, {"n": 3}]
        for backend in ("fast", "reference"):
            seen = []
            async def validate(value):
                seen.append(value)
                return Invalid((ValidationFailure("bad"),)) if value in (1, 3) else Valid(value + 1)
            result = await (each_list(dict[str, int]) >> item("n", int)).modify_validated_async(
                validate, backend=backend
            )(source)
            self.assertEqual(seen, [1, 2, 3])
            self.assertEqual(result, Invalid((
                ValidationFailure("bad", (Segment("index", 0), Segment("key", "n"))),
                MissingStructure((Segment("index", 2), Segment("key", "n"))),
                ValidationFailure("bad", (Segment("index", 3), Segment("key", "n"))),
            )))
        self.assertEqual(source, [{"n": 1}, {"n": 2}, {}, {"n": 3}])

    async def test_prism_nonmatch_and_require_match(self):
        optic = each_list(int) >> prism(
            lambda n: Hit(n) if n > 0 else Miss(n), int, name="positive"
        )
        async def check(n):
            return Ok(n + 1)
        self.assertEqual(await optic.modify_result_async(check)([-1, 2]), Ok([-1, 3]))
        self.assertEqual(
            await optic.modify_result_async(check, require_match=True)([-1, 2]),
            Err(NonMatch((Segment("index", 0), Segment("optic", "positive")))),
        )

    async def test_custom_walk_result_short_circuits_effects(self):
        def walk(app, effect, source):
            first = effect(source[0])
            second = effect(source[1])
            return app.lift2(lambda a, b: (a, b), first, second)
        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="custom")
        seen = []
        async def check(n):
            seen.append(n)
            return Err(ValidationFailure("stop")) if n == 1 else Ok(n)
        self.assertEqual(
            await optic.modify_result_async(check, backend="reference")((1, 2)),
            Err(ValidationFailure("stop", (Segment("visit", 0),))),
        )
        self.assertEqual(seen, [1])

    async def test_cancel_is_not_a_validation_error_and_cleans_resources(self):
        entered = asyncio.Event()
        events = []
        @asynccontextmanager
        async def resource():
            events.append("enter")
            try:
                yield
            finally:
                await asyncio.sleep(0)
                events.append("exit")
        async def check(value):
            async with resource():
                entered.set()
                await asyncio.Future()
            return Valid(value)
        task = asyncio.create_task(each_list(int).modify_validated_async(check)([1, 2]))
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(events, ["enter", "exit"])

    async def test_unexpected_exception_propagates_by_identity(self):
        error = RuntimeError("bug")
        async def crash(value):
            raise error
        with self.assertRaises(RuntimeError) as caught:
            await each_list(int).modify_result_async(crash)([1, 2])
        self.assertIs(caught.exception, error)


if __name__ == "__main__":
    unittest.main()
