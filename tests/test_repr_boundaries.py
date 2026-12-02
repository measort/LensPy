"""Descriptions stay passive and bounded at metadata and composition boundaries."""

from __future__ import annotations

import unittest

from lenspy import AsyncUpdate, CheckedUpdate, Read, Update, item, lens
from lenspy._display import (
    OPERATION_DESCRIPTION_LIMIT,
    Description,
    _plain_string,
    callable_name,
    type_name,
)


class HostileString(str):
    """Any dynamic string operation is a failure, including f-string display."""

    def fail(self, *_args, **_kwargs):
        raise AssertionError("a string subclass hook was invoked")

    __str__ = fail
    __repr__ = fail
    __len__ = fail
    __getitem__ = fail
    __eq__ = fail
    __ne__ = fail
    __format__ = fail
    __iter__ = fail
    __add__ = fail
    __radd__ = fail
    __getattribute__ = fail


class DescriptionBoundaryTests(unittest.TestCase):
    def test_metadata_is_exact_bounded_text_without_subclass_hooks(self):
        def callback(_value):
            raise AssertionError("callback executed")

        class Payload:
            pass

        for text in ("short", "m" * 100_000):
            hostile = HostileString(text)
            plain = _plain_string(hostile)
            self.assertIs(type(plain), str)
            self.assertLessEqual(len(plain), 120)
            self.assertEqual(plain, text if len(text) <= 120 else text[:117] + "...")
            callback.__module__ = hostile
            callback.__qualname__ = hostile
            Payload.__module__ = hostile
            Payload.__qualname__ = hostile
            for name in (callable_name(callback), type_name(Payload)):
                self.assertIs(type(name), str)
                self.assertLessEqual(len(name), 120)
            rendered = Description(hostile).render()
            self.assertIs(type(rendered), str)
            self.assertEqual(rendered, plain)
        self.assertIsNone(_plain_string(object()))

    def test_direct_operations_normalize_subclasses_at_construction(self):
        def run(_source):
            raise AssertionError("source accessed or callback executed")

        async def run_async(_source):
            raise AssertionError("source accessed or callback executed")

        for factory, callback in (
            (Read, run),
            (Update, run),
            (CheckedUpdate, run),
            (AsyncUpdate, run_async),
        ):
            for label in (HostileString("original"), HostileString("x" * 100_000)):
                with self.subTest(factory=factory.__name__):
                    prepared = factory(callback, label)
                    self.assertIs(type(prepared._description), str)
                    self.assertLessEqual(len(prepared._description), OPERATION_DESCRIPTION_LIMIT)
                    self.assertLessEqual(len(repr(prepared)), OPERATION_DESCRIPTION_LIMIT + 40)
                    self.assertIs(prepared.compile(), prepared)

    def test_long_chains_bound_owned_descriptions_not_only_repr(self):
        def callback(_source):
            raise AssertionError("source accessed or callback executed")

        async def callback_async(_source):
            raise AssertionError("source accessed or callback executed")

        focus = lens(callback, callback, name=HostileString("source"))
        chains = (
            (focus.reader(), lambda prepared: prepared.then(callback)),
            (focus.modify(callback), lambda prepared: prepared.then(callback)),
            (focus.modify_async(callback_async), lambda prepared: prepared.then(callback)),
            (focus.modify_async(callback_async), lambda prepared: prepared.then_async(callback_async)),
        )
        for prepared, append in chains:
            with self.subTest(operation=type(prepared).__name__):
                for _ in range(5000):
                    prepared = append(prepared)
                description = prepared._description
                self.assertLessEqual(len(description), OPERATION_DESCRIPTION_LIMIT)
                self.assertTrue(description.endswith("..."))
                self.assertLessEqual(len(repr(prepared)), OPERATION_DESCRIPTION_LIMIT + 40)
                # Appending after truncation keeps the explicit omitted suffix;
                # it must not pretend the new callback immediately follows it.
                self.assertEqual(append(prepared)._description, description)

    def test_short_descriptions_and_sequential_execution_are_preserved(self):
        events = []

        def increment(value):
            events.append(("increment", value))
            return value + 1

        def double(value):
            events.append(("double", value))
            return value * 2

        increment.__module__ = double.__module__ = "tests"
        increment.__qualname__ = "increment"
        double.__qualname__ = "double"
        reader = item("value", int).reader().then(increment).then(double)
        updater = Update(increment, "increment").then(double)
        self.assertEqual(repr(updater), "Update(increment >> tests.double, backend='fast')")
        self.assertEqual(events, [])
        self.assertEqual(reader({"value": 3}), 8)
        self.assertEqual(updater(3), 8)
        self.assertEqual(events, [("increment", 3), ("double", 4)] * 2)


class AsyncDescriptionBoundaryTests(unittest.IsolatedAsyncioTestCase):
    async def test_bounded_descriptions_preserve_mixed_async_order(self):
        events = []

        async def begin(value):
            events.append(("begin", value))
            return value + 1

        def double(value):
            events.append(("double", value))
            return value * 2

        async def finish(value):
            events.append(("finish", value))
            return value - 1

        prepared = AsyncUpdate(begin, HostileString("begin")).then(double).then_async(finish)
        repr(prepared)
        self.assertEqual(events, [])
        self.assertEqual(await prepared(3), 7)
        self.assertEqual(events, [("begin", 3), ("double", 4), ("finish", 8)])




class OpticDescriptionCacheTests(unittest.TestCase):
    def test_render_is_cached_across_repr_and_update_binding(self):
        from unittest.mock import patch

        optic = item("value", int)
        original_render = Description.render
        calls = []

        def counted(description, limit=16):
            calls.append((description, limit))
            return original_render(description, limit)

        with patch.object(Description, "render", counted):
            first_repr = repr(optic)
            first = optic.modify(lambda value: value + 1)
            second = optic.modify(lambda value: value + 2)
            self.assertEqual(repr(optic), first_repr)

        self.assertEqual(len(calls), 1)
        self.assertEqual(first({"value": 1}), {"value": 2})
        self.assertEqual(second({"value": 1}), {"value": 3})

    def test_composition_has_an_independent_lazy_cache(self):
        from unittest.mock import patch

        outer = item("outer", dict)
        inner = item("value", int)
        original_render = Description.render
        calls = []

        def counted(description, limit=16):
            calls.append(description)
            return original_render(description, limit)

        with patch.object(Description, "render", counted):
            repr(outer)
            composed = outer >> inner
            self.assertEqual(len(calls), 1)
            update = composed.modify(lambda value: value + 1)
            repr(composed)
            composed.modify(lambda value: value + 2)
            self.assertEqual(len(calls), 2)

        self.assertEqual(update({"outer": {"value": 1}}), {"outer": {"value": 2}})

    def test_cached_optic_description_does_not_change_render_limits(self):
        optic = item("value", int)
        expected = optic._description.render(limit=2)
        optic.modify(lambda value: value)
        self.assertEqual(optic._description.render(limit=2), expected)
        self.assertEqual(optic._render_description(), optic._description.render())

    def test_concurrent_first_access_returns_consistent_descriptions(self):
        from concurrent.futures import ThreadPoolExecutor

        optic = item("value", int)
        expected = repr(optic)

        def bind(index):
            update = optic.modify(lambda value: value + index)
            return repr(optic), update({"value": 1})

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(bind, range(96)))

        self.assertTrue(all(description == expected for description, _ in results))
        self.assertEqual(
            [value for _, value in results],
            [{"value": 1 + i} for i in range(96)],
        )
        self.assertEqual(optic._render_description(), optic._rendered_description)


if __name__ == "__main__":
    unittest.main()
