"""Sequential effects, resource ownership and ordinary async interoperability."""

from __future__ import annotations

import asyncio
import unittest
from contextlib import asynccontextmanager
from dataclasses import dataclass
from importlib.util import find_spec

from lenspy import (
    AsyncUpdate,
    Hit,
    Miss,
    ValidationRejected,
    affine,
    at_index,
    custom_lens,
    custom_traversal,
    dataclass_field,
    each_list,
    field,
    item,
    lens,
    prism,
)

BACKENDS = ("fast", "reference")


class AsyncTests(unittest.IsolatedAsyncioTestCase):
    async def test_preparation_repr_and_call_do_not_touch_source_or_callback(self):
        events = []

        def get(source):
            events.append("get")
            return source["value"]

        def put(source, value):
            events.append("put")
            return {**source, "value": value}

        class Callback:
            def __repr__(self):
                raise AssertionError("callback repr must not be invoked")

            def __call__(self, value):
                events.append("create-awaitable")

                async def change():
                    events.append("await")
                    return value + 1

                return change()

        for backend in BACKENDS:
            events.clear()
            update = lens(get, put, name="value").modify_async(Callback(), backend=backend)
            self.assertIsInstance(update, AsyncUpdate)
            self.assertIs(update.compile(), update)
            self.assertIn("AsyncUpdate", repr(update))
            self.assertIn("Callback", repr(update))
            self.assertNotIn(" object at 0x", repr(update))
            pending = update({"value": 2})
            self.assertTrue(asyncio.iscoroutine(pending))
            self.assertEqual(events, [])
            self.assertEqual(await pending, {"value": 3})
            self.assertEqual(events, ["get", "create-awaitable", "await", "put"])

    async def test_nested_updates_are_sequential_and_match_sync(self):
        source = [{"xs": [1, 2], "keep": []}, {"xs": [3], "keep": []}]
        optic = each_list(dict) >> item("xs", list) >> each_list(int, str)

        for backend in BACKENDS:
            events = []

            async def stringify(value):
                events.append(("start", value))
                await asyncio.sleep(0)
                events.append(("end", value))
                return str(value)

            result = await optic.modify_async(stringify, backend=backend)(source)
            expected = optic.modify(str, backend=backend)(source)
            self.assertEqual(result, expected)
            self.assertEqual(
                events,
                [("start", 1), ("end", 1), ("start", 2), ("end", 2), ("start", 3), ("end", 3)],
            )
            self.assertEqual(source[0]["xs"], [1, 2])
            self.assertIs(result[0]["keep"], source[0]["keep"])

    async def test_failure_stops_later_getters_and_awaitable_creation(self):
        source = [1, 2, 3]
        for backend in BACKENDS:
            events = []

            def get(value):
                events.append(("get", value))
                return value

            def change(value):
                events.append(("create", value))

                async def result():
                    if value == 2:
                        raise ValueError("stop")
                    return value + 10

                return result()

            optic = each_list(int) >> lens(get, lambda source, value: value, name="observed")
            with self.assertRaisesRegex(ValueError, "stop"):
                await optic.modify_async(change, backend=backend)(source)
            self.assertEqual(events, [("get", 1), ("create", 1), ("get", 2), ("create", 2)])
            self.assertEqual(source, [1, 2, 3])

    async def test_cancellation_cleans_callback_context_and_skips_later_foci(self):
        for backend in BACKENDS:
            entered = asyncio.Event()
            events = []

            @asynccontextmanager
            async def resource(value):
                events.append(("enter", value))
                try:
                    yield
                finally:
                    await asyncio.sleep(0)
                    events.append(("exit", value))

            def callback(value):
                events.append(("create", value))

                async def run():
                    async with resource(value):
                        entered.set()
                        await asyncio.Future()
                    return value

                return run()

            update = each_list(int).modify_async(callback, backend=backend)
            source = [1, 2, 3]
            task = asyncio.create_task(update(source))
            await asyncio.wait_for(entered.wait(), timeout=5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual(events, [("create", 1), ("enter", 1), ("exit", 1)])
            self.assertEqual(source, [1, 2, 3])

    async def test_same_prepared_operation_has_isolated_concurrent_invocations(self):
        for backend in BACKENDS:
            arrivals = set()
            both_entered = asyncio.Event()

            async def change(value):
                if value in (1, 10):
                    arrivals.add(value)
                    if len(arrivals) == 2:
                        both_entered.set()
                    await both_entered.wait()
                return value + 1

            update = each_list(int).modify_async(change, backend=backend)
            first, second = await asyncio.wait_for(
                asyncio.gather(update([1, 2]), update([10, 20])), timeout=5
            )
            self.assertEqual(first, [2, 3])
            self.assertEqual(second, [11, 21])

    async def test_prism_and_affine_skip_misses_and_preserve_target(self):
        for backend in BACKENDS:
            seen = []

            async def change(value):
                seen.append(value)
                return str(value + 1)

            selected = prism(
                lambda value: Hit(value) if value > 0 else Miss("absent"),
                lambda value: f"present:{value}",
                name="positive-text",
            )
            operation = selected.modify_async(change, backend=backend)
            self.assertEqual(await operation(-1), "absent")
            self.assertEqual(seen, [])
            self.assertEqual(await operation(2), "present:3")
            optional = affine(
                lambda source: Hit(source["x"]) if "x" in source else Miss(source),
                lambda source, value: {**source, "x": value},
                name="optional-x",
            )
            missing = {"keep": []}
            self.assertIs(await optional.modify_async(change, backend=backend)(missing), missing)
            self.assertEqual(seen, [2])
            self.assertEqual(await optional.modify_async(change, backend=backend)({"x": 4}), {"x": "5"})

    async def test_empty_missing_and_unsupported_containers_skip_callback(self):
        class ListSubclass(list):
            pass

        class DictSubclass(dict):
            pass

        def forbidden(value):
            self.fail("callback must not be invoked")

        for backend in BACKENDS:
            empty = []
            self.assertIs(await each_list(int).modify_async(forbidden, backend=backend)(empty), empty)
            cases = (
                (item("x", int), {}, KeyError),
                (at_index(1, int), [1], IndexError),
                (item("x", int), DictSubclass(x=1), TypeError),
                (each_list(int), ListSubclass([1]), TypeError),
            )
            for optic, source, error in cases:
                with self.subTest(backend=backend, error=error):
                    with self.assertRaises(error):
                        await optic.modify_async(forbidden, backend=backend)(source)

    async def test_bound_method_dataclass_rebuild_and_chaining(self):
        @dataclass(frozen=True)
        class Record:
            count: int

        class Service:
            async def increment(self, value: int) -> int:
                return value + 1

        count = field(dataclass_field(Record, "count", int))
        record = Record(2)
        service = Service()
        for backend in BACKENDS:
            self.assertEqual(await count.bind(record).modify_async(service.increment, backend=backend), Record(3))
            update = count.modify_async(service.increment, backend=backend)
            total = update.then(count.reader()).then_async(service.increment)
            self.assertEqual(await total(record), 4)
            self.assertEqual(record, Record(2))

    async def test_custom_profunctor_and_wander_preserve_python_operation_order(self):
        def left(p, body):
            return p.dimap(lambda pair: pair, lambda pair: pair, p.first(body))

        def walk(app, action, source):
            # Construction order is observable in Python. Reusing a value must
            # not re-run its callback when later combinators refer to it twice.
            first = action(source[0])
            second = action(source[1])
            swapped = app.lift2(lambda b, a: (a, b), second, first)
            return app.lift2(lambda pair, again: (*pair, again), swapped, first)

        pair = custom_lens(left, name="pair.left")
        repeated = custom_traversal(lambda p, body: p.wander(walk, body), name="shared-effects")
        for backend in BACKENDS:
            seen = []

            async def change(value):
                seen.append(value)
                return value * 10

            self.assertEqual(await pair.modify_async(change, backend=backend)((2, "keep")), (20, "keep"))
            seen.clear()
            self.assertEqual(await repeated.modify_async(change, backend=backend)((2, 3)), (20, 30, 20))
            self.assertEqual(seen, [2, 3])

    async def test_opaque_wander_plans_before_effects_and_stops_after_failure(self):
        events = []

        def walk(app, action, source):
            first = action(source[0])
            events.append("planned-first")
            second = action(source[1])
            events.append("planned-second")
            return app.lift2(lambda a, b: (a, b), first, second)

        def change(value):
            events.append(("create", value))

            async def run():
                raise ValueError("stop")

            return run()

        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="opaque")
        for backend in BACKENDS:
            events.clear()
            with self.assertRaisesRegex(ValueError, "stop"):
                await optic.modify_async(change, backend=backend)((1, 2))
            self.assertEqual(events, ["planned-first", "planned-second", ("create", 1)])

    async def test_reference_large_walk_is_stack_safe(self):
        async def change(value):
            return value + 1

        source = list(range(5000))
        result = await each_list(int).modify_async(change, backend="reference")(source)
        self.assertEqual(result, list(range(1, 5001)))

    async def test_ordinary_callback_can_return_a_future(self):
        def change(value):
            future = asyncio.get_running_loop().create_future()
            future.set_result(value + 1)
            return future

        for backend in BACKENDS:
            self.assertEqual(await each_list(int).modify_async(change, backend=backend)([1, 2]), [2, 3])

    async def test_callback_and_rebuilder_exceptions_propagate_unchanged(self):
        error = RuntimeError("business failure")

        def broken_callback(value):
            raise error

        async def value(value):
            return value

        def broken_put(source, value):
            raise error

        for backend in BACKENDS:
            operations = (
                item("x", int).modify_async(broken_callback, backend=backend),
                lens(lambda source: source["x"], broken_put, name="broken").modify_async(value, backend=backend),
            )
            for operation in operations:
                with self.assertRaises(RuntimeError) as caught:
                    await operation({"x": 1})
                self.assertIs(caught.exception, error)

    @unittest.skipUnless(find_spec("pydantic") is not None, "optional Pydantic extra is absent")
    async def test_pydantic_validates_the_awaited_replacement(self):
        from pydantic import BaseModel, Field as ModelField

        from lenspy.pydantic import pydantic_field

        class Record(BaseModel):
            count: int = ModelField(gt=0)

        count = field(pydantic_field(Record, "count", int))
        source = Record(count=2)

        async def valid(value):
            await asyncio.sleep(0)
            return value + 1

        async def invalid(value):
            return -value

        for backend in BACKENDS:
            self.assertEqual(await count.modify_async(valid, backend=backend)(source), Record(count=3))
            with self.assertRaises(ValidationRejected):
                await count.modify_async(invalid, backend=backend)(source)
            self.assertEqual(source.count, 2)


class AsyncInteropTests(unittest.TestCase):
    def test_asyncio_run_accepts_operation_coroutine(self):
        async def change(value):
            return value + 1

        operation = item("x", int).modify_async(change)
        self.assertEqual(asyncio.run(operation({"x": 1})), {"x": 2})
        self.assertEqual(asyncio.run(operation({"x": 10})), {"x": 11})

    def test_internal_async_descriptions_are_passive(self):
        from lenspy._async import AsyncFastP, AsyncFunctionP, _AsyncApp

        class Value:
            def __repr__(self):
                raise AssertionError("source repr must not be invoked")

        app = _AsyncApp()
        deferred = app.pure(Value())
        for value in (app, deferred, AsyncFunctionP(), AsyncFastP()):
            description = repr(value)
            self.assertTrue(description)
            self.assertNotIn(" object at 0x", description)
            self.assertLess(len(description), 100)


if __name__ == "__main__":
    unittest.main()
