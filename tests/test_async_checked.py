"""Sequential Result and accumulating validation contracts."""

import asyncio
import inspect
import unittest
from contextlib import asynccontextmanager
from importlib.util import find_spec

from lenspy import (
    AsyncUpdate,
    Err,
    Hit,
    Invalid,
    Miss,
    MissingStructure,
    NonMatch,
    Ok,
    Segment,
    Valid,
    ValidationFailure,
    ValidationRejected,
    affine,
    at_index,
    custom_affine,
    custom_lens,
    custom_traversal,
    each_list,
    field,
    item,
    lens,
    prism,
)


def async_version(fn):
    async def run(value):
        await asyncio.sleep(0)
        return fn(value)

    return run


def pair_walk(app, effect, source):
    return app.lift2(lambda a, b: (a, b), effect(source[0]), effect(source[1]))


class AsyncCheckedTests(unittest.IsolatedAsyncioTestCase):
    async def test_result_stops_before_later_lookup_or_awaitable_creation(self):
        events = []

        def read(value):
            events.append(("get", value))
            return value

        def rebuild(old, new):
            events.append(("put", old))
            return new

        def factory(value):
            events.append(("create", value))

            async def run():
                await asyncio.sleep(0)
                events.append(("await", value))
                return Err(ValidationFailure("bad")) if value == 2 else Ok(value + 10)

            return run()

        def rebuild_batch(_, values):
            self.fail(f"unexpected batch reconstruction: {values}")

        optic = (
            lens(lambda batch: batch, rebuild_batch, name="batch")
            >> each_list(int)
            >> lens(read, rebuild, name="read")
        )
        source = [1, 2, 3]
        operation = optic.modify_result_async(factory)
        pending = operation(source)
        self.assertTrue(inspect.iscoroutine(pending))
        self.assertEqual(events, [])
        self.assertEqual(
            await pending,
            Err(ValidationFailure("bad", (
                Segment("optic", "batch"), Segment("index", 1), Segment("optic", "read"),
            ))),
        )
        self.assertEqual(events, [
            ("get", 1), ("create", 1), ("await", 1), ("put", 1),
            ("get", 2), ("create", 2), ("await", 2),
        ])
        self.assertEqual(source, [1, 2, 3])

    async def test_accumulation_preserves_sync_order_and_path_prefixes(self):
        events = []
        relative = (Segment("validation", "rule"),)

        def validate(value):
            events.append(("validate", value))
            if value == 1:
                return Invalid((
                    ValidationFailure("first", relative, "one"),
                    ValidationFailure("second", code="two"),
                ))
            if value == 4:
                raise ValidationRejected(ValidationFailure("explicit"))
            return Valid(value + 10)

        def put(old, new):
            events.append(("put", old["n"]))
            if old["n"] == 2:
                raise ValidationRejected(ValidationFailure("rebuild", (Segment("key", "n"),)))
            return new

        def rebuild_batch(_, values):
            self.fail(f"unexpected batch reconstruction: {values}")

        row = lens(lambda obj: obj, put, name="row") >> item("n", int)
        optic = lens(lambda batch: batch, rebuild_batch, name="batch") >> each_list(dict) >> row
        source = [{"n": 1}, {}, {"n": 2}, {"n": 3}, {"n": 4}]
        sync = optic.modify_validated(validate)(source)
        sync_events = events.copy()
        events.clear()
        self.assertEqual(await optic.modify_validated_async(async_version(validate))(source), sync)
        self.assertEqual(events, sync_events)
        self.assertEqual(events, [
            ("validate", 1), ("validate", 2), ("put", 2),
            ("validate", 3), ("put", 3), ("validate", 4),
        ])
        self.assertEqual(source, [{"n": 1}, {}, {"n": 2}, {"n": 3}, {"n": 4}])

        def address(index, *suffix):
            return (Segment("optic", "batch"), Segment("index", index), *suffix)

        row_key = (Segment("optic", "row"), Segment("key", "n"))
        self.assertEqual(sync, Invalid((
            ValidationFailure("first", address(0, *row_key, *relative), "one"),
            ValidationFailure("second", address(0, *row_key), "two"),
            MissingStructure(address(1, *row_key)),
            ValidationFailure("rebuild", address(2, Segment("key", "n"))),
            ValidationFailure("explicit", address(4, *row_key)),
        )))

    async def test_nonmatch_residual_focused_none_and_structural_absence(self):
        def match(value):
            return Miss(("unchanged", value)) if value == "skip" else Hit(value)

        optics = (
            prism(match, lambda value: ("hit", value), name="optional"),
            affine(match, lambda _, value: ("hit", value), name="optional"),
        )
        seen = []

        async def result(value):
            seen.append(value)
            return Ok(value)

        async def validate(value):
            seen.append(value)
            return Valid(value)

        for optic in optics:
            with self.subTest(optic=optic):
                seen.clear()
                self.assertEqual(await optic.modify_result_async(result)("skip"), Ok(("unchanged", "skip")))
                self.assertEqual(await optic.modify_validated_async(validate)("skip"), Valid(("unchanged", "skip")))
                issue = NonMatch((Segment("optic", "optional"),))
                self.assertEqual(await optic.modify_result_async(result, require_match=True)("skip"), Err(issue))
                self.assertEqual(
                    await optic.modify_validated_async(validate, require_match=True)("skip"),
                    Invalid((issue,)),
                )
                self.assertEqual(seen, [])
                self.assertEqual(await optic.modify_result_async(result)(None), Ok(("hit", None)))
                self.assertEqual(seen, [None])

        seen.clear()
        self.assertEqual(
            await at_index(2, int).modify_result_async(result)([1]),
            Err(MissingStructure((Segment("index", 2),))),
        )
        self.assertEqual(
            await item("n", int).modify_validated_async(validate)({}),
            Invalid((MissingStructure((Segment("key", "n"),)),)),
        )
        empty = []
        self.assertIs((await each_list(int).modify_result_async(result, require_match=True)(empty)).value, empty)
        self.assertIs(
            (await each_list(int).modify_validated_async(validate, require_match=True)(empty)).value,
            empty,
        )
        with self.assertRaises(TypeError):
            await item("n", int).modify_result_async(result)([])
        self.assertEqual(seen, [])

    async def test_explicit_rejection_and_invalid_callback_protocol(self):
        optic = each_list(int)
        first, second = ValidationFailure("first"), ValidationFailure("second")

        def rejected(_):
            raise ValidationRejected(first, second)

        for reject in (rejected, async_version(rejected)):
            with self.subTest(reject=reject):
                self.assertEqual(
                    await optic.modify_result_async(reject)([1]),
                    Err(ValidationFailure("first", (Segment("index", 0),))),
                )
                self.assertEqual(
                    await optic.modify_validated_async(reject)([1]),
                    Invalid((
                        ValidationFailure("first", (Segment("index", 0),)),
                        ValidationFailure("second", (Segment("index", 0),)),
                    )),
                )

        with self.assertRaisesRegex(TypeError, "Ok or Err"):
            await optic.modify_result_async(async_version(Valid))([1])
        with self.assertRaisesRegex(TypeError, "Valid or Invalid"):
            await optic.modify_validated_async(async_version(Ok))([1])

    async def test_ordinary_exceptions_propagate_even_after_a_domain_failure(self):
        problem = KeyError("from user code")
        optic = each_list(int)
        seen = []

        def raise_error(_):
            raise problem

        async def validate(value):
            seen.append(value)
            if value == 1:
                return Invalid((ValidationFailure("first"),))
            raise problem

        for operation in (
            optic.modify_result_async(raise_error),
            optic.modify_result_async(async_version(raise_error)),
            optic.modify_validated_async(validate),
            lens(raise_error, lambda _, value: value, name="broken").modify_result_async(async_version(Ok)),
        ):
            with self.assertRaises(KeyError) as caught:
                await operation([1, 2, 3])
            self.assertIs(caught.exception, problem)
        self.assertEqual(seen, [1, 2])

    async def test_cancellation_cleans_up_and_leaves_no_scheduled_focus(self):
        generic = custom_traversal(lambda p, body: p.wander(pair_walk, body), name="pair")
        for optic, accumulate, source in (
            (each_list(int), False, [1, 2, 3]),
            (each_list(int), True, [1, 2, 3]),
            (generic, True, (2, 3)),
        ):
            with self.subTest(optic=optic, accumulate=accumulate):
                entered = asyncio.Event()
                waiter = asyncio.get_running_loop().create_future()
                events = []

                @asynccontextmanager
                async def resource():
                    events.append("enter")
                    entered.set()
                    try:
                        yield
                    finally:
                        events.append("exit")

                def factory(value):
                    events.append(("create", value))

                    async def run():
                        if value == 2:
                            events.append(asyncio.current_task())
                            async with resource():
                                await waiter
                        if accumulate and value == 1:
                            return Invalid((ValidationFailure("before cancellation"),))
                        return Valid(value) if accumulate else Ok(value)

                    return run()

                prepare = optic.modify_validated_async if accumulate else optic.modify_result_async
                operation = prepare(factory)
                task = asyncio.create_task(operation(source))
                try:
                    await asyncio.wait_for(entered.wait(), timeout=3)
                finally:
                    task.cancel()
                    with self.assertRaises(asyncio.CancelledError):
                        await task
                earlier = [("create", 1)] if source[0] == 1 else []
                self.assertEqual(events, [*earlier, ("create", 2), task, "enter", "exit"])
                self.assertTrue(waiter.cancelled())
                fresh = (4, 5) if optic is generic else [4, 5]
                self.assertEqual(await operation(fresh), Valid(fresh) if accumulate else Ok(fresh))

    async def test_independent_calls_isolate_errors_and_await_one_focus_at_a_time(self):
        events = []

        def factory(value):
            events.append(("create", value))
            future = asyncio.get_running_loop().create_future()

            def complete():
                events.append(("complete", value))
                future.set_result(
                    Valid(value) if value > 0 else Invalid((ValidationFailure(str(value)),))
                )

            asyncio.get_running_loop().call_soon(complete)
            return future

        update = each_list(int).modify_validated_async(factory)
        a, b = await asyncio.gather(update([-1, 10]), update([20, -2]))
        self.assertEqual(a, Invalid((ValidationFailure("-1", (Segment("index", 0),)),)))
        self.assertEqual(b, Invalid((ValidationFailure("-2", (Segment("index", 1),)),)))
        for first, second in ((-1, 10), (20, -2)):
            self.assertLess(events.index(("complete", first)), events.index(("create", second)))

    async def test_custom_wander_orders_deferred_maps_and_effects_and_reuses_values(self):
        events = []

        def walk(app, effect, source):
            def mapped(value):
                events.append(("map", value))
                return value * 10

            first = app.map(mapped, effect(source[0]))
            second = app.map(mapped, effect(source[1]))
            return app.lift2(lambda a, b: (b, a, a), first, second)

        def validate(value):
            events.append(("validate", value))
            return Valid(value) if value > 0 else Invalid((ValidationFailure("bad"),))

        def result(value):
            events.append(("result", value))
            return Ok(value) if value > 0 else Err(ValidationFailure("bad"))

        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="shared")
        for source in ((1, 2), (-1, 2), (-1, -2)):
            for sync, asynchronous, cb in (
                (optic.modify_validated, optic.modify_validated_async, validate),
                (optic.modify_result, optic.modify_result_async, result),
            ):
                created = []

                def factory(value):
                    created.append(value)
                    return async_version(cb)(value)

                expected = sync(cb)(source)
                order = events.copy()
                events.clear()
                self.assertEqual(await asynchronous(factory)(source), expected)
                self.assertEqual(events, order)
                self.assertEqual(created, [value for stage, value in order if stage == cb.__name__])
                self.assertEqual(events.count((cb.__name__, source[0])), 1)
                if source[0] < 0:
                    self.assertNotIn(("map", source[0]), events)
                events.clear()
        self.assertEqual(await optic.modify_validated_async(async_version(Valid))((1, 2)), Valid((20, 10, 10)))

    async def test_walk_rejection_follows_already_recorded_effects(self):
        def walk(app, effect, source):
            app.map(lambda value: value, effect(source[0]))
            raise ValidationRejected(ValidationFailure("walk"))

        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="walk")
        bad = ValidationFailure("focus")
        visit = ValidationFailure("focus", (Segment("visit", 0),))
        self.assertEqual(await optic.modify_result_async(async_version(lambda _: Err(bad)))([0]), Err(visit))
        self.assertEqual(
            await optic.modify_validated_async(async_version(lambda _: Invalid((bad,))))([0]),
            Invalid((visit, ValidationFailure("walk"))),
        )

    async def test_unexpected_walk_planning_exception_propagates_without_creating_awaitables(self):
        problem = RuntimeError("walk planning")

        def walk(app, effect, source):
            effect(source[0])
            raise problem

        def factory(_):
            self.fail("callback ran during planning")

        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="broken")
        for prepare in (optic.modify_result_async, optic.modify_validated_async):
            with self.assertRaises(RuntimeError) as caught:
                await prepare(factory)([1])
            self.assertIs(caught.exception, problem)

    async def test_custom_first_dimap_and_right_preserve_sync_semantics(self):
        def rebuild(_):
            raise ValidationRejected(ValidationFailure("pair", (Segment("index", 1),)))

        pair = custom_lens(lambda p, body: p.dimap(tuple, rebuild, p.first(body)), name="pair")
        choice = custom_affine(lambda p, body: p.right(body), name="choice")
        for optic, source in ((pair, (1, "keep")), (choice, Hit(1)), (choice, Miss("keep"))):
            for require_match in (False, True):
                self.assertEqual(
                    await optic.modify_result_async(async_version(Ok), require_match=require_match)(source),
                    optic.modify_result(Ok, require_match=require_match)(source),
                )
                self.assertEqual(
                    await optic.modify_validated_async(async_version(Valid), require_match=require_match)(source),
                    optic.modify_validated(Valid, require_match=require_match)(source),
                )

    async def test_lens_laws_and_type_changing_success(self):
        optic = item("n", int)
        source = {"n": 1, "keep": object()}
        converted = each_list(int, str)
        for prepare, convert, success in (
            (optic.modify_result_async, converted.modify_result_async, Ok),
            (optic.modify_validated_async, converted.modify_validated_async, Valid),
        ):
            self.assertEqual(await prepare(async_version(success))(source), success(source))
            put = prepare(async_version(lambda _: success(2)))
            changed = (await put(source)).value
            self.assertEqual(optic.view(changed), 2)
            self.assertIs(changed["keep"], source["keep"])
            put_again = prepare(async_version(lambda _: success(3)))
            self.assertEqual(await put_again(changed), await put_again(source))
            self.assertEqual(await convert(async_version(lambda n: success(str(n))))([1, 2]), success(["1", "2"]))

    async def test_invalid_issue_concatenation_keeps_order_under_reassociation(self):
        def walk_left(app, effect, source):
            a, b, c = (effect(value) for value in source)
            return app.lift2(lambda ab, z: (*ab, z), app.lift2(lambda x, y: (x, y), a, b), c)

        def walk_right(app, effect, source):
            a, b, c = (effect(value) for value in source)
            return app.lift2(lambda x, bc: (x, *bc), a, app.lift2(lambda y, z: (y, z), b, c))

        source = (1, 2, 3)
        for walk in (walk_left, walk_right):
            optic = custom_traversal(lambda p, body: p.wander(walk, body), name="group")
            self.assertEqual(await optic.modify_validated_async(async_version(Valid))(source), Valid(source))
            self.assertEqual(
                await optic.modify_validated_async(async_version(
                    lambda value: Invalid((ValidationFailure(str(value)),))
                ))(source),
                Invalid(tuple(
                    ValidationFailure(str(value), (Segment("visit", index),))
                    for index, value in enumerate(source)
                )),
            )

    async def test_passive_repr_lazy_source_borrowing_and_chaining(self):
        class Key:
            def __repr__(self):
                raise AssertionError("key repr")

            def __hash__(self):
                events.append("lookup")
                return 1

        class Callback:
            def __repr__(self):
                raise AssertionError("callback repr")

            def __call__(self, value):
                events.append(value)
                return async_version(Ok)(value)

        events = []
        key = Key()
        source = {key: 1}
        events.clear()
        optic = item(key, int)
        prepared = optic.modify_result_async(Callback(), require_match=True)
        accumulating = optic.modify_validated_async(Callback(), require_match=True)
        self.assertIsInstance(prepared, AsyncUpdate)
        self.assertIs(prepared.compile(), prepared)
        self.assertIn("modify_result_async=", repr(prepared))
        self.assertIn("modify_validated_async=", repr(accumulating))
        self.assertIn("require_match=True", repr(prepared))
        self.assertIn("Callback", repr(prepared))
        pending = prepared(source)
        self.assertEqual(events, [])
        source[key] = 20
        self.assertEqual(await pending, Ok({key: 20}))
        self.assertIn(20, events)
        chained = prepared.then(lambda outcome: outcome.value).then_async(async_version(len))
        self.assertEqual(await chained(source), 1)
        failed = prepared.then(lambda outcome: isinstance(outcome, Err))
        self.assertTrue(await failed({}))

    async def test_bound_async_checked_methods(self):
        optic = item("n", int)
        source = {"n": 1}

        async def result(value):
            return Ok(value + 1)

        async def validated(value):
            return Valid(value + 1)

        bound = optic.bind(source)
        self.assertEqual(await bound.modify_result_async(result), Ok({"n": 2}))
        self.assertEqual(
            await bound.modify_validated_async(validated), Valid({"n": 2})
        )
        self.assertEqual(source, {"n": 1})

    @unittest.skipUnless(find_spec("pydantic") is not None, "optional Pydantic extra is absent")
    async def test_pydantic_revalidates_awaited_replacements_at_parent_paths(self):
        from pydantic import BaseModel, Field as ModelField

        from lenspy.pydantic import pydantic_field

        class Record(BaseModel):
            count: int = ModelField(gt=0)

        optic = each_list(Record) >> field(pydantic_field(Record, "count", int))
        source = [Record(count=1), Record(count=2)]

        def validate(value):
            return Valid(0) if value == 1 else Invalid((ValidationFailure("service"),))

        expected = optic.modify_validated(validate)(source)
        self.assertEqual(await optic.modify_validated_async(async_version(validate))(source), expected)
        self.assertEqual([issue.path for issue in expected.errors], [
            (Segment("index", 0), Segment("field", "count")),
            (Segment("index", 1), Segment("field", "count")),
        ])
        seen = []

        def result(value):
            seen.append(value)
            return Ok(0)

        self.assertEqual(await optic.modify_result_async(async_version(result))(source), Err(expected.errors[0]))
        self.assertEqual(seen, [1])
        self.assertEqual([record.count for record in source], [1, 2])


if __name__ == "__main__":
    unittest.main()
