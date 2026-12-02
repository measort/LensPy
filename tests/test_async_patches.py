"""Sequential Async Patch shares addressing and atomic reconstruction."""

import asyncio
import random
import unittest
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import ClassVar

from lenspy import (
    AsyncEdit,
    AsyncUpdate,
    Invalid,
    MissingStructure,
    Segment,
    Valid,
    ValidationFailure,
    ValidationRejected,
    at_index,
    dataclass_field,
    each_list,
    edit,
    edit_with,
    edit_with_async,
    field,
    item,
    lens,
    patch,
    patch_async,
)


@dataclass(frozen=True)
class Interval:
    lower: int
    upper: int
    constructions: ClassVar[list[tuple[int, int]]] = []

    def __post_init__(self):
        self.constructions.append((self.lower, self.upper))
        if self.upper - self.lower != 10:
            raise ValidationRejected(ValidationFailure("width", code="width"))


@dataclass(frozen=True)
class Record:
    left: Interval
    right: Interval
    kept: Interval
    label: str
    constructions: ClassVar[list[str]] = []

    def __post_init__(self):
        self.constructions.append(self.label)


LOWER = field(dataclass_field(Interval, "lower", int))
UPPER = field(dataclass_field(Interval, "upper", int))
LEFT = field(dataclass_field(Record, "left", Interval))
RIGHT = field(dataclass_field(Record, "right", Interval))
LABEL = field(dataclass_field(Record, "label", str))


async def add_ten(value):
    await asyncio.sleep(0)
    return value + 10


class AsyncPatchTests(unittest.IsolatedAsyncioTestCase):
    async def test_mixed_edits_await_in_order_and_rebuild_each_parent_once(self):
        source = Record(Interval(1, 11), Interval(2, 12), Interval(3, 13), "old")
        Interval.constructions.clear()
        Record.constructions.clear()
        events = []
        owner = asyncio.current_task()

        def factory(label):
            def create(value):
                events.append(("create", label, value))

                async def run():
                    self.assertIs(asyncio.current_task(), owner)
                    await asyncio.sleep(0)
                    self.assertEqual(Interval.constructions, [])
                    self.assertEqual(Record.constructions, [])
                    events.append(("complete", label, value))
                    return value + 10

                return run()

            return create

        def synchronous(value):
            self.assertEqual(Interval.constructions, [])
            events.append(("sync", "right.lower", value))
            return value + 10

        def future(value):
            events.append(("future", "right.upper", value))
            pending = asyncio.get_running_loop().create_future()
            asyncio.get_running_loop().call_soon(pending.set_result, value + 10)
            return pending

        async def validate(candidate):
            events.append(("validate", candidate.label))
            self.assertEqual(Interval.constructions, [(11, 21), (12, 22)])
            self.assertEqual(Record.constructions, ["new"])
            await asyncio.sleep(0)
            return Valid(candidate)

        batch = patch_async(
            edit_with_async(LEFT >> LOWER, factory("left.lower")),
            edit_with(RIGHT >> LOWER, synchronous),
            edit_with_async(LEFT >> UPPER, factory("left.upper")),
            edit_with_async(RIGHT >> UPPER, future),
            edit(LABEL, "new"),
            validate_async=validate,
        )
        self.assertIsInstance(batch, AsyncUpdate)
        self.assertIs(batch.compile(), batch)
        pending = batch(source)
        self.assertEqual(events, [])
        changed = (await pending).value
        self.assertEqual(events, [
            ("create", "left.lower", 1), ("complete", "left.lower", 1),
            ("sync", "right.lower", 2),
            ("create", "left.upper", 11), ("complete", "left.upper", 11),
            ("future", "right.upper", 12), ("validate", "new"),
        ])
        self.assertEqual((changed.left.lower, changed.left.upper), (11, 21))
        self.assertEqual((changed.right.lower, changed.right.upper), (12, 22))
        self.assertIs(changed.kept, source.kept)
        self.assertEqual((source.left.lower, source.right.lower, source.label), (1, 2, "old"))

    async def test_prepared_plan_is_passive_and_reads_all_original_addresses_first(self):
        events = []

        class Key:
            def __init__(self, label):
                self.label = label

            def __hash__(self):
                events.append(("read-key", self.label))
                return hash(self.label)

            def __repr__(self):
                raise AssertionError("business key repr")

        class Callback:
            def __call__(self, value):
                events.append(("create", value))
                return add_ten(value)

            def __repr__(self):
                raise AssertionError("business callback repr")

        a, b = Key("a"), Key("b")
        source = {a: 1}
        change = edit_with_async(item(a, int), Callback())
        self.assertIsInstance(change, AsyncEdit)
        batch = patch_async(change, edit(item(b, int), 7))
        events.clear()  # Address-plan construction may hash keys, not read a source.
        self.assertIn("AsyncEdit(", repr(change))
        self.assertIn("patch_async(", repr(batch))
        pending = batch(source)
        self.assertEqual(events, [])
        self.assertEqual(await pending, Invalid((MissingStructure((Segment("key", b),)),)))
        self.assertEqual(events, [("read-key", "a"), ("read-key", "b")])

        pending = batch(source)
        source[a] = 5
        source[b] = 2
        events.clear()
        outcome = await pending
        self.assertEqual(events[:3], [("read-key", "a"), ("read-key", "b"), ("create", 5)])
        self.assertEqual(list(outcome.value.values()), [15, 7])
        self.assertEqual(list(source.values()), [5, 2])

    async def test_lookup_rejection_type_errors_and_missing_skip_all_callbacks(self):
        issue = ValidationFailure("lookup rejected", (Segment("validation", "key"),))
        calls = []

        class Key:
            failed = False

            def __hash__(self):
                if self.failed:
                    raise ValidationRejected(issue)
                return 37

        def create(value):
            calls.append(value)
            return add_ten(value)

        key = Key()
        source = {key: 1}
        optic = item(key, int)
        batch = patch_async(edit_with_async(optic, create), validate=lambda _: self.fail("validator called"))
        key.failed = True
        expected = Invalid((ValidationFailure(
            issue.message, (Segment("key", key),) + issue.path, issue.code
        ),))
        self.assertEqual(await batch(source), expected)
        key.failed = False
        with self.assertRaises(TypeError):
            await batch([1])
        self.assertEqual(await batch({}), Invalid((MissingStructure((Segment("key", key),)),)))
        self.assertEqual(calls, [])
        self.assertEqual(list(source.values()), [1])

    async def test_callback_rejection_preserves_group_and_skips_later_edits(self):
        source = {"values": [1, 2, 3]}
        values = item("values", list)
        relative = (Segment("validation", "rule"),)
        failures = (ValidationFailure("one", relative, "first"), ValidationFailure("two"))
        prefix = (Segment("key", "values"), Segment("index", 1))
        expected = Invalid(tuple(
            ValidationFailure(issue.message, prefix + issue.path, issue.code)
            for issue in failures
        ))
        for kind in ("factory", "await", "sync"):
            with self.subTest(kind=kind):
                calls = []

                def first(value):
                    calls.append(("first", value))
                    return add_ten(value)

                def reject(value):
                    calls.append(("reject", value))
                    raise ValidationRejected(*failures)

                async def reject_later(value):
                    await asyncio.sleep(0)
                    return reject(value)

                failure_edit = (
                    edit_with(values >> at_index(1, int), reject)
                    if kind == "sync"
                    else edit_with_async(values >> at_index(1, int), reject_later if kind == "await" else reject)
                )
                outcome = await patch_async(
                    edit_with_async(values >> at_index(0, int), first),
                    failure_edit,
                    edit_with_async(values >> at_index(2, int), lambda _: self.fail("later callback created")),
                    validate=lambda _: self.fail("validator called"),
                )(source)
                self.assertEqual(outcome, expected)
                self.assertEqual(calls, [("first", 1), ("reject", 2)])
                self.assertEqual(source, {"values": [1, 2, 3]})

    async def test_independent_rebuild_errors_accumulate_like_sync_patch(self):
        source = Record(Interval(1, 11), Interval(2, 12), Interval(3, 13), "old")
        Interval.constructions.clear()
        Record.constructions.clear()

        async def invalid(_):
            return 5

        outcome = await patch_async(
            edit_with_async(LEFT >> LOWER, invalid),
            edit(RIGHT >> UPPER, 9),
            validate=lambda _: self.fail("ancestor failed"),
        )(source)
        self.assertEqual(outcome, Invalid((
            ValidationFailure("width", (Segment("field", "left"),), "width"),
            ValidationFailure("width", (Segment("field", "right"),), "width"),
        )))
        self.assertEqual(Interval.constructions, [(5, 11), (2, 9)])
        self.assertEqual(Record.constructions, [])
        self.assertEqual(outcome, patch(edit(LEFT >> LOWER, 5), edit(RIGHT >> UPPER, 9))(source))
        self.assertEqual((source.left.lower, source.right.upper), (1, 12))

    async def test_final_validator_contract_and_chaining(self):
        source = {"n": 1}
        n = item("n", int)
        change = edit_with_async(n, add_ten)
        relative = (Segment("key", "n"),)
        failure = Invalid((ValidationFailure("rejected", relative),))

        def normalize(candidate):
            self.assertEqual(candidate, {"n": 11})
            return Valid({"n": candidate["n"] + 1})

        async def normalize_async(candidate):
            await asyncio.sleep(0)
            return normalize(candidate)

        async def rejected(_):
            return failure

        async def raised(_):
            raise ValidationRejected(*failure.errors)

        for batch in (
            patch_async(change, validate=normalize),
            patch_async(change, validate_async=normalize_async),
        ):
            self.assertEqual(await batch(source), Valid({"n": 12}))
            self.assertEqual(await batch.then(lambda result: result.value["n"])(source), 12)
        self.assertIs(await patch_async(change, validate_async=rejected)(source), failure)
        self.assertEqual(await patch_async(change, validate_async=raised)(source), failure)
        self.assertTrue(await patch_async(change, validate_async=rejected).then(
            lambda result: isinstance(result, Invalid)
        )(source))
        with self.assertRaisesRegex(ValueError, "not both"):
            patch_async(change, validate=normalize, validate_async=normalize_async)
        with self.assertRaisesRegex(TypeError, "validator must return"):
            await patch_async(change, validate=lambda _: None)(source)

        async def malformed(_):
            return None

        with self.assertRaisesRegex(TypeError, "validator must return"):
            await patch_async(change, validate_async=malformed)(source)
        self.assertEqual(source, {"n": 1})

    async def test_unexpected_exceptions_keep_identity(self):
        problem = RuntimeError("unexpected")
        n = item("n", int)
        source = {"n": 1}

        def factory(_):
            raise problem

        async def fail(_):
            await asyncio.sleep(0)
            raise problem

        for batch in (
            patch_async(edit_with_async(n, factory)),
            patch_async(edit_with_async(n, fail)),
            patch_async(edit(n, 2), validate_async=fail),
        ):
            with self.assertRaises(RuntimeError) as error:
                await batch(source)
            self.assertIs(error.exception, problem)
            self.assertEqual(source, {"n": 1})

    async def test_cancellation_cleans_current_edit_and_never_creates_later_awaitable(self):
        source = Interval(1, 11)
        Interval.constructions.clear()
        entered = asyncio.Event()
        blocker = asyncio.get_running_loop().create_future()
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
                if value == 1:
                    events.append(asyncio.current_task())
                    async with resource():
                        await blocker
                return value + 10

            return run()

        batch = patch_async(
            edit_with_async(LOWER, factory), edit_with_async(UPPER, factory)
        )
        task = asyncio.create_task(batch(source))
        try:
            await asyncio.wait_for(entered.wait(), timeout=3)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(events, [("create", 1), task, "enter", "exit"])
        self.assertTrue(blocker.cancelled())
        self.assertEqual(Interval.constructions, [])
        self.assertEqual((source.lower, source.upper), (1, 11))
        fresh = Interval(20, 30)
        self.assertEqual(await batch(fresh), Valid(Interval(30, 40)))

    async def test_cancellation_during_final_validation_preserves_source(self):
        source = {"n": 1}
        entered = asyncio.Event()
        blocker = asyncio.get_running_loop().create_future()
        events = []

        async def validator(candidate):
            events.append(("candidate", candidate["n"]))
            entered.set()
            try:
                await blocker
            finally:
                events.append("cleanup")
            return Valid(candidate)

        batch = patch_async(edit(item("n", int), 2), validate_async=validator).then(
            lambda _: self.fail("successor ran after cancellation")
        )
        task = asyncio.create_task(batch(source))
        try:
            await asyncio.wait_for(entered.wait(), timeout=3)
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(events, [("candidate", 2), "cleanup"])
        self.assertTrue(blocker.cancelled())
        self.assertEqual(source, {"n": 1})

    async def test_independent_calls_do_not_share_values_or_errors(self):
        async def check(value):
            await asyncio.sleep(0)
            if value < 0:
                raise ValidationRejected(ValidationFailure("negative"))
            return value + 10

        operation = patch_async(edit_with_async(item("a", int), check), edit_with_async(item("b", int), check))
        first, second = {"a": -1, "b": 2}, {"a": 3, "b": 4}
        failed, succeeded = await asyncio.gather(operation(first), operation(second))
        self.assertEqual(failed, Invalid((ValidationFailure("negative", (Segment("key", "a"),)),)))
        self.assertEqual(succeeded, Valid({"a": 13, "b": 14}))
        self.assertEqual(first, {"a": -1, "b": 2})
        self.assertEqual(second, {"a": 3, "b": 4})
        self.assertEqual(await operation(second), succeeded)

    async def test_address_restrictions_and_no_implicit_await_of_payload(self):
        async def unexpected(_):
            self.fail("ran while preparing addresses")

        whole = item("values", list)
        ancestor = edit_with_async(whole, unexpected)
        descendant = edit(whole >> at_index(0, int), 1)
        for edits in ((ancestor, ancestor), (ancestor, descendant), (descendant, ancestor)):
            with self.assertRaisesRegex(ValueError, "overlapping"):
                patch_async(*edits)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            patch_async(edit(item(1, int), 1), edit_with_async(item(True, int), unexpected))
        with self.assertRaisesRegex(TypeError, "patch edits require"):
            edit_with_async(lens(lambda x: x, lambda _, x: x, name="opaque"), unexpected)
        with self.assertRaisesRegex(TypeError, "patch edits require"):
            edit_with_async(each_list(int), unexpected)
        with self.assertRaisesRegex(TypeError, "require patch_async"):
            patch(ancestor)

        class Payload:
            def __await__(self):
                raise AssertionError("awaitable payload interpreted as an effect")

        payload = Payload()
        slot = item("payload", Payload)
        result = await patch_async(edit(slot, payload))({"payload": Payload()})
        self.assertIs(result.value["payload"], payload)
        result = await patch_async(edit_with(slot, lambda _: payload))({"payload": Payload()})
        self.assertIs(result.value["payload"], payload)

    async def test_disjoint_pure_edits_lift_to_async_and_commute_in_value(self):
        rng = random.Random(718)
        x = item("values", list) >> at_index(0, int)
        y = item("values", list) >> at_index(2, int)
        sync = patch(edit_with(x, lambda n: n + 10), edit_with(y, lambda n: n * 2))

        async def twice(n):
            return n * 2

        first = patch_async(edit_with_async(x, add_ten), edit_with_async(y, twice))
        reverse = patch_async(edit_with_async(y, twice), edit_with_async(x, add_ten))
        lifted = patch_async(edit_with(x, lambda n: n + 10), edit_with(y, lambda n: n * 2))
        for _ in range(24):
            values = [rng.randrange(-20, 21) for _ in range(3)]
            original = values.copy()
            keep = []
            source = {"values": values, "keep": keep}
            expected = sync(source)
            for operation in (first, reverse, lifted):
                outcome = await operation(source)
                self.assertEqual(outcome, expected)
                self.assertIs(outcome.value["keep"], keep)
                self.assertIs(source["values"], values)
                self.assertEqual(values, original)
                self.assertEqual(source["values"][1], outcome.value["values"][1])

    async def test_pydantic_validates_only_the_final_awaited_candidate(self):
        try:
            from pydantic import BaseModel, model_validator
            from lenspy.pydantic import pydantic_field
        except ImportError:
            self.skipTest("optional Pydantic extra is absent")

        class Bounds(BaseModel):
            lower: int
            upper: int
            candidates: ClassVar[list[tuple[int, int]]] = []

            @model_validator(mode="after")
            def verify(self):
                self.candidates.append((self.lower, self.upper))
                if self.upper - self.lower != 10:
                    raise ValueError("width must be ten")
                return self

        source = Bounds(lower=1, upper=11)
        lower = field(pydantic_field(Bounds, "lower", int))
        upper = field(pydantic_field(Bounds, "upper", int))
        Bounds.candidates.clear()
        with self.assertRaises(ValidationRejected):
            await lower.modify_async(add_ten).then_async(upper.modify_async(add_ten))(source)
        self.assertEqual(Bounds.candidates, [(11, 11)])
        Bounds.candidates.clear()
        changed = (await patch_async(
            edit_with_async(lower, add_ten), edit_with_async(upper, add_ten)
        )(source)).value
        self.assertEqual(Bounds.candidates, [(11, 21)])
        self.assertEqual((changed.lower, changed.upper), (11, 21))
        self.assertEqual((source.lower, source.upper), (1, 11))
        failed = await patch_async(
            edit_with_async(item("nested", Bounds) >> lower, add_ten)
        )({"nested": source})
        self.assertIsInstance(failed, Invalid)
        self.assertEqual(failed.errors[0].path, (Segment("key", "nested"),))
        self.assertEqual(failed.errors[0].code, "value_error")


class AsyncPatchInteropTests(unittest.TestCase):
    def test_standard_coroutine_works_with_asyncio_run(self):
        batch = patch_async(edit_with_async(item("n", int), add_ten))
        self.assertEqual(asyncio.run(batch({"n": 1})), Valid({"n": 11}))
