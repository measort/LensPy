"""Differential contracts for the shared algebra and specialized runners."""

import random
import unittest
from dataclasses import dataclass, replace
from unittest.mock import call, patch as mock_patch

from lenspy import (
    Err,
    Invalid,
    MissingStructure,
    NonMatch,
    Ok,
    Segment,
    Valid,
    ValidationFailure,
    ValidationRejected,
    custom_lens,
    custom_traversal,
    each_list,
    item,
)


def asynchronous(fn):
    async def run(value):
        return fn(value)

    return run


@dataclass(frozen=True, slots=True)
class AnnotatedFailure(ValidationFailure):
    severity: int = 7


class EffectAlgebraTests(unittest.IsolatedAsyncioTestCase):
    async def test_nested_index_and_integer_key_paths_are_distinct(self):
        optic = each_list(dict) >> item(0, list) >> each_list(dict) >> item(1, int)
        marker = object()
        source = [{0: [{1: -1}, {1: 2, "keep": marker}, {}]}, {0: [{1: -2}]}, {}]
        original = [{0: [{1: -1}, {1: 2, "keep": marker}, {}]}, {0: [{1: -2}]}, {}]
        relative = AnnotatedFailure("negative", (Segment("validation", "range"),))
        seen = []

        def validate(value):
            seen.append(value)
            return Invalid((relative,)) if value < 0 else Valid(value + 1)

        def address(outer, inner):
            return (Segment("index", outer), Segment("key", 0),
                    Segment("index", inner), Segment("key", 1))

        expected = Invalid((
            replace(relative, path=address(0, 0) + relative.path),
            MissingStructure(address(0, 2)),
            replace(relative, path=address(1, 0) + relative.path),
            MissingStructure((Segment("index", 2), Segment("key", 0))),
        ))
        self.assertEqual(optic.modify_validated(validate)(source), expected)
        self.assertEqual(seen, [-1, 2, -2])
        seen.clear()
        self.assertEqual(await optic.modify_validated_async(asynchronous(validate))(source), expected)
        self.assertEqual(seen, [-1, 2, -2])
        self.assertEqual(source, original)
        self.assertEqual(relative.path, (Segment("validation", "range"),))

    async def test_materialized_issues_keep_kind_and_extension_fields(self):
        relative = (Segment("optic", "rule"),)
        issues = (
            MissingStructure(relative),
            NonMatch(relative),
            ValidationFailure("bad", relative, "rule"),
            AnnotatedFailure("annotated", relative, "custom", severity=3),
        )
        optic = each_list(int)
        expected = tuple(replace(issue, path=(Segment("index", 0),) + relative) for issue in issues)
        for issue, located in zip(issues, expected, strict=True):
            fn = lambda _: Err(issue)
            for outcome in (optic.modify_result(fn)([1]),
                            await optic.modify_result_async(asynchronous(fn))([1])):
                self.assertEqual(outcome, Err(located))
                self.assertIs(type(outcome.error), type(issue))
                self.assertIsNot(outcome.error, issue)
        validate = lambda _: Invalid(issues)
        for outcome in (optic.modify_validated(validate)([1]),
                        await optic.modify_validated_async(asynchronous(validate))([1])):
            self.assertEqual(outcome, Invalid(expected))
            self.assertEqual(outcome.errors[-1].severity, 3)
        # Empty prefix keeps the original issue object, rather than copying it.
        identity = custom_lens(lambda p, body: body, name="identity")
        self.assertIs(identity.modify_result(lambda _: Err(issues[-1]))(1).error, issues[-1])
        self.assertIs((await identity.modify_validated_async(asynchronous(validate))(1)).errors[-1], issues[-1])

    async def test_known_list_paths_only_materialize_on_rejection(self):
        optic = each_list(list) >> each_list(int)
        issue = ValidationFailure("bad")
        validate = lambda n: Valid(n) if n >= 0 else Invalid((issue, issue))
        sync = optic.modify_validated(validate)
        awaited = optic.modify_validated_async(asynchronous(validate))
        with mock_patch("lenspy._checked.Segment", wraps=Segment) as segment:
            self.assertEqual(sync([[1, 2], [3]]), Valid([[1, 2], [3]]))
            self.assertEqual(await awaited([[1, 2], [3]]), Valid([[1, 2], [3]]))
            segment.assert_not_called()
            expected = Invalid((ValidationFailure("bad", (Segment("index", 1), Segment("index", 0))),) * 2)
            self.assertEqual(sync([[1], [-1]]), expected)
            self.assertEqual(segment.call_args_list, [call("index", 1), call("index", 0)])
            segment.reset_mock()
            self.assertEqual(await awaited([[1], [-1]]), expected)
            self.assertEqual(segment.call_args_list, [call("index", 1), call("index", 0)])

    async def test_success_subclasses_and_effect_mismatch(self):
        class SubOk(Ok[int]):
            pass

        class SubValid(Valid[int]):
            pass

        optic = each_list(int)
        for method, async_method, accept, reject in (
            (optic.modify_result, optic.modify_result_async, SubOk, SubValid),
            (optic.modify_validated, optic.modify_validated_async, SubValid, SubOk),
        ):
            fn = lambda value: accept(value + 1)
            expected = Ok([2, 3]) if accept is SubOk else Valid([2, 3])
            self.assertEqual(method(fn)([1, 2]), expected)
            self.assertEqual(await async_method(asynchronous(fn))([1, 2]), expected)
            with self.assertRaises(TypeError):
                method(reject)([1])
            with self.assertRaises(TypeError):
                await async_method(asynchronous(reject))([1])

    async def test_hash_rejection_keeps_lookup_and_rebuild_path_boundaries(self):
        issue = ValidationFailure("hash rejection", (Segment("validation", "hash"),))

        class Key:
            def __init__(self):
                self.calls = 0
                self.fail_at = None

            def __hash__(self):
                self.calls += 1
                if self.calls == self.fail_at:
                    raise ValidationRejected(issue)
                return 101

        for fail_at in (1, 2):
            for awaited in (False, True):
                key = Key()
                source = {key: 1}
                key.calls = 0
                key.fail_at = fail_at
                visited = []

                def focus(value):
                    visited.append(value)
                    return Ok(value + 1)

                optic = item(key, int)
                result = (await optic.modify_result_async(asynchronous(focus))(source)
                          if awaited else optic.modify_result(focus)(source))
                expected = replace(issue, path=(Segment("key", key),) + issue.path) if fail_at == 1 else issue
                self.assertEqual(result, Err(expected))
                self.assertEqual(visited, [] if fail_at == 1 else [1])
                self.assertEqual(key.calls, fail_at)
                self.assertEqual(list(source.values()), [1])

    async def test_dimap_identity_and_composition_across_runners(self):
        identity = custom_lens(lambda p, body: body, name="identity")
        dimap_identity = custom_lens(lambda p, body: p.dimap(lambda x: x, lambda x: x, body), name="dimap-id")
        nested = custom_lens(lambda p, body: p.dimap(
            lambda x: x + 1, lambda x: x - 1,
            p.dimap(lambda x: x * 2, lambda x: x // 2, body),
        ), name="nested")
        fused = custom_lens(lambda p, body: p.dimap(
            lambda x: (x + 1) * 2, lambda x: x // 2 - 1, body,
        ), name="fused")
        change = lambda n: n + 4
        for left, right in ((identity, dimap_identity), (nested, fused)):
            for source in range(-3, 4):
                for backend in ("fast", "reference"):
                    plain = left.modify(change, backend=backend)(source)
                    self.assertEqual(right.modify(change, backend=backend)(source), plain)
                    self.assertEqual(await left.modify_async(asynchronous(change), backend=backend)(source), plain)
                    self.assertEqual(await right.modify_async(asynchronous(change), backend=backend)(source), plain)
                for sync, awaited, wrap in (("modify_result", "modify_result_async", Ok),
                                             ("modify_validated", "modify_validated_async", Valid)):
                    fn = lambda n: wrap(change(n))
                    self.assertEqual(getattr(left, sync)(fn)(source), wrap(plain))
                    self.assertEqual(getattr(right, sync)(fn)(source), wrap(plain))
                    self.assertEqual(await getattr(right, awaited)(asynchronous(fn))(source), wrap(plain))

    async def test_traversal_composition_and_pure_lifting_on_random_inputs(self):
        rng = random.Random(617)
        optic = each_list(list) >> each_list(int)
        f, g = lambda n: n + 3, lambda n: n * 2
        for _ in range(24):
            source = [[rng.randrange(-8, 9) for _ in range(rng.randrange(6))]
                      for _ in range(rng.randrange(6))]
            original = [row.copy() for row in source]
            expected = [[g(f(n)) for n in row] for row in source]
            for backend in ("fast", "reference"):
                self.assertEqual(optic.modify(lambda n: n, backend=backend)(source), source)
                self.assertEqual(optic.modify(f, backend=backend).then(optic.modify(g, backend=backend))(source), expected)
                self.assertEqual(optic.modify(lambda n: g(f(n)), backend=backend)(source), expected)
                first = optic.modify_async(asynchronous(f), backend=backend)
                second = optic.modify_async(asynchronous(g), backend=backend)
                self.assertEqual(await first.then_async(second)(source), expected)
            self.assertEqual(optic.modify_result(lambda n: Ok(g(f(n))))(source), Ok(expected))
            self.assertEqual(await optic.modify_result_async(asynchronous(lambda n: Ok(g(f(n)))))(source), Ok(expected))
            self.assertEqual(optic.modify_validated(lambda n: Valid(g(f(n))))(source), Valid(expected))
            self.assertEqual(await optic.modify_validated_async(asynchronous(lambda n: Valid(g(f(n)))))(source), Valid(expected))
            self.assertEqual(source, original)

    async def test_long_checked_wander_accumulates_in_order_without_rebuilding(self):
        def rebuild(*_):
            self.fail("dependent rebuild must not run")

        def walk(app, effect, source):
            value = app.pure(None)
            for item in source:
                value = app.lift2(rebuild, value, effect(item))
            return app.map(rebuild, value)

        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="long")
        seen = []

        def reject(value):
            seen.append(value)
            return Invalid((ValidationFailure(str(value)),))

        source = list(range(3000))
        expected = Invalid(tuple(ValidationFailure(str(n), (Segment("visit", n),)) for n in source))
        self.assertEqual(optic.modify_validated(reject)(source), expected)
        self.assertEqual(seen, source)
        seen.clear()
        self.assertEqual(await optic.modify_validated_async(asynchronous(reject))(source), expected)
        self.assertEqual(seen, source)

    async def test_partial_rebuilds_are_not_a_safe_reassociation_law(self):
        # Issue concatenation is associative for a fixed schedule of failures.
        # Reassociating a rejecting rebuild can change which dependencies fail
        # before it runs. Both interpreters must preserve the declared grouping.
        def reject_pair(a, b):
            raise ValidationRejected(ValidationFailure("pair"))

        def left(app, effect, source):
            a, b, c = (effect(value) for value in source)
            return app.lift2(lambda ab, z: (*ab, z), app.lift2(reject_pair, a, b), c)

        def right(app, effect, source):
            a, b, c = (effect(value) for value in source)
            return app.lift2(lambda x, bc: reject_pair(x, bc[0]), a,
                             app.lift2(lambda y, z: (y, z), b, c))

        def validate(value):
            return Valid(value) if value > 0 else Invalid((ValidationFailure("third"),))

        third = ValidationFailure("third", (Segment("visit", 2),))
        for walk, expected in (
            (left, Invalid((third, ValidationFailure("pair")))),
            (right, Invalid((third,))),
        ):
            optic = custom_traversal(lambda p, body: p.wander(walk, body), name="partial")
            self.assertEqual(optic.modify_validated(validate)((1, 2, -1)), expected)
            self.assertEqual(await optic.modify_validated_async(asynchronous(validate))((1, 2, -1)), expected)


class SyncIsolationTests(unittest.TestCase):
    def test_sync_treats_awaitable_payload_as_value_without_async_tape(self):
        class Payload:
            def __await__(self):
                raise AssertionError("sync runner must not await a value")

        payload = Payload()

        def walk(app, effect, source):
            return app.map(lambda value: [value], effect(source[0]))

        for optic in (each_list(int, Payload), custom_traversal(lambda p, body: p.wander(walk, body), name="walk")):
            with mock_patch("lenspy._async._AsyncApp", side_effect=AssertionError("async tape in sync runner")):
                for backend in ("fast", "reference"):
                    self.assertIs(optic.modify(lambda _: payload, backend=backend)([1])[0], payload)
                self.assertIs(optic.modify_result(lambda _: Ok(payload))([1]).value[0], payload)
                self.assertIs(optic.modify_validated(lambda _: Valid(payload))([1]).value[0], payload)
