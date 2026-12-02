"""Differential contracts for ST-4 optic description memoization."""
from __future__ import annotations

import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lenspy import Update, item
from lenspy import _engine
from lenspy._display import callable_name


def baseline_bind(optic, callback):
    """The pre-cache modify path, retained as a differential reference."""
    run = _engine.prepare_update(optic._recipe, callback, "fast")
    return Update(
        run,
        f"{optic._description.render()}, modify={callable_name(callback)}",
        "fast",
    )


class DescriptionMemoizationTests(unittest.TestCase):
    def test_cached_and_baseline_updates_have_identical_behavior(self):
        optic = item("payload", dict) >> item("value", int)
        events_a = []
        events_b = []

        def callback_a(value):
            events_a.append(value)
            return value + 1

        def callback_b(value):
            events_b.append(value)
            return value + 1

        baseline = baseline_bind(optic, callback_a)
        cached = optic.modify(callback_b, backend="fast")
        self.assertEqual(repr(cached), repr(baseline))
        self.assertIs(cached.compile(), cached)
        source = {"payload": {"value": 4}, "untouched": []}
        original_untouched = source["untouched"]
        self.assertEqual(cached(source), baseline(source))
        self.assertEqual(events_a, events_b)
        self.assertEqual(events_a, [4, 4])
        self.assertIs(source["untouched"], original_untouched)
        self.assertEqual(source["payload"]["value"], 4)

    def test_missing_structure_does_not_populate_wrong_cache_state(self):
        optic = item("payload", dict) >> item("value", int)
        cached = optic.modify(lambda value: value + 1)
        with self.assertRaises(KeyError):
            cached({"payload": {}})
        self.assertIsInstance(optic._rendered_description, str)
        self.assertEqual(cached({"payload": {"value": 1}}), {"payload": {"value": 2}})

    def test_each_composition_gets_its_own_description_cache(self):
        outer = item("payload", dict)
        outer.modify(lambda value: value)
        self.assertIsInstance(outer._rendered_description, str)

        composed = outer >> item("value", int)
        self.assertIsNone(composed._rendered_description)
        first = composed.modify(lambda value: value + 1)
        self.assertIsInstance(composed._rendered_description, str)
        self.assertEqual(first({"payload": {"value": 1}}), {"payload": {"value": 2}})

    def test_concurrent_binding_is_reusable_and_does_not_share_callbacks(self):
        optic = item("value", int)
        expected_description = repr(optic)

        def bind(index):
            update = optic.modify(lambda value: value + index)
            return repr(update), update({"value": 10})

        with ThreadPoolExecutor(max_workers=12) as pool:
            results = list(pool.map(bind, range(96)))

        self.assertEqual(
            [value for _, value in results],
            [10 + index for index in range(96)],
        )
        self.assertTrue(all(description.startswith("Update(") for description, _ in results))
        self.assertEqual(repr(optic), expected_description)


if __name__ == "__main__":
    unittest.main()
