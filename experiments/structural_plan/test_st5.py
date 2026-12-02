"""Differential tests for callback-independent recipe interpretation."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lenspy import (
    Hit,
    Miss,
    Update,
    affine,
    custom_lens,
    custom_traversal,
    each_list,
    item,
    lens,
    prism,
)
from st5 import prepare_optic


class PreparedOpticTests(unittest.TestCase):
    def compare(self, optic, source, callbacks):
        prepared = prepare_optic(optic, assume_pure_recipe=True)
        baseline = tuple(optic.modify(callback, backend="fast") for callback in callbacks)
        candidate = tuple(prepared.bind(callback) for callback in callbacks)
        self.assertEqual([repr(update) for update in candidate], [repr(update) for update in baseline])
        for actual, expected in zip(candidate, baseline, strict=True):
            self.assertEqual(actual(source), expected(source))
        return prepared, baseline, candidate

    def test_recipe_cache_requires_explicit_purity_assertion(self):
        optic = item("value", int)
        with self.assertRaisesRegex(ValueError, "assume_pure_recipe"):
            prepare_optic(optic)

    def test_nested_item_and_each_list_matches_reusable_fast_updates(self):
        optic = (
            item("groups", list[dict])
            >> each_list(dict)
            >> item("rows", list[dict])
            >> each_list(dict)
            >> item("value", int)
        )
        source = {
            "groups": [
                {"rows": [{"value": 1}, {"value": 2}]},
                {"rows": []},
                {"rows": [{"value": 3}]},
            ],
            "untouched": [],
        }
        events = []
        callbacks = (
            lambda value: events.append(("a", value)) or value + 1,
            lambda value: events.append(("b", value)) or value * 2,
        )
        prepared = prepare_optic(optic, assume_pure_recipe=True)
        first = prepared.bind(callbacks[0])
        second = prepared.bind(callbacks[1])
        expected_first = optic.modify(callbacks[0], backend="fast")
        expected_second = optic.modify(callbacks[1], backend="fast")
        candidate_results = (first(source), second(source))
        candidate_trace = events.copy()
        events.clear()
        baseline_results = (expected_first(source), expected_second(source))
        baseline_trace = events.copy()
        self.assertEqual(candidate_results, baseline_results)
        self.assertEqual(candidate_trace, baseline_trace)
        self.assertEqual(
            candidate_trace,
            [
                ("a", 1), ("a", 2), ("a", 3),
                ("b", 1), ("b", 2), ("b", 3),
            ],
        )
        self.assertEqual(source["groups"][0]["rows"][0]["value"], 1)
        self.assertIs(first.compile(), first)
        self.assertEqual(repr(first), repr(expected_first))

    def test_empty_traversal_and_identity_follow_fast_runner(self):
        optic = each_list(int)
        prepared = prepare_optic(optic, assume_pure_recipe=True)
        empty = []
        self.assertIs(prepared.bind(lambda value: value + 1)(empty), empty)
        source = [1, 2, 3]
        self.assertEqual(prepared.bind(lambda value: value + 1)(source), [2, 3, 4])
        self.assertEqual(source, [1, 2, 3])

    def test_type_changing_traversal(self):
        optic = each_list(int, str)
        prepared = prepare_optic(optic, assume_pure_recipe=True)
        self.assertEqual(prepared.bind(str)([1, 2, 3]), ["1", "2", "3"])

    def test_custom_lens_and_custom_traversal_use_the_same_algebra(self):
        custom = custom_lens(
            lambda p, body: p.lens(
                lambda source: source["payload"],
                lambda source, value: {**source, "payload": value},
                body,
            ),
            name="custom.payload",
        )
        prepared = prepare_optic(custom, assume_pure_recipe=True)
        self.assertEqual(prepared.bind(lambda value: value + "!")({"payload": "x"}), {"payload": "x!"})

        traversal = custom_traversal(
            lambda p, body: p.each_list(body),
            name="custom.each",
        )
        prepared_traversal = prepare_optic(traversal, assume_pure_recipe=True)
        self.assertEqual(prepared_traversal.bind(lambda value: value * 2)([1, 2]), [2, 4])

    def test_prism_and_affine_match_and_miss_paths(self):
        positive = prism(
            lambda value: Hit(value) if value > 0 else Miss(f"miss:{value}"),
            lambda value: f"hit:{value}",
            name="positive",
        )
        prepared_positive = prepare_optic(positive, assume_pure_recipe=True)
        update = prepared_positive.bind(lambda value: value + 1)
        self.assertEqual(update(2), "hit:3")
        self.assertEqual(update(-2), "miss:-2")

        maybe = affine(
            lambda source: Hit(source["value"]) if "value" in source else Miss(source),
            lambda source, value: {**source, "value": value},
            name="maybe.value",
        )
        prepared_maybe = prepare_optic(maybe, assume_pure_recipe=True)
        update_maybe = prepared_maybe.bind(lambda value: value * 2)
        self.assertEqual(update_maybe({"value": 3}), {"value": 6})
        missing = {"other": True}
        self.assertIs(update_maybe(missing), missing)

    def test_callback_order_exception_and_reuse_match_fast_update(self):
        optic = each_list(dict) >> item("value", int)
        source = [{"value": 1}, {"value": 2}, {"value": 3}]
        prepared = prepare_optic(optic, assume_pure_recipe=True)
        events = []
        failure = RuntimeError("stop")

        def callback(value):
            events.append(value)
            if value == 2:
                raise failure
            return value + 10

        candidate = prepared.bind(callback)
        baseline = optic.modify(callback, backend="fast")
        for update in (candidate, baseline):
            events.clear()
            with self.assertRaises(RuntimeError) as raised:
                update(source)
            self.assertIs(raised.exception, failure)
            self.assertEqual(events, [1, 2])
        self.assertEqual(source, [{"value": 1}, {"value": 2}, {"value": 3}])
        self.assertEqual(candidate([{"value": 4}]), [{"value": 14}])

    def test_recipe_interpretation_is_cached_but_user_callback_is_not(self):
        interpretations = []
        optic = custom_lens(
            lambda p, body: interpretations.append("recipe") or p.item("value", body),
            name="observed.recipe",
        )
        prepared = prepare_optic(optic, assume_pure_recipe=True)
        self.assertEqual(interpretations, ["recipe"])
        calls = []
        first = prepared.bind(lambda value: calls.append(("a", value)) or value + 1)
        second = prepared.bind(lambda value: calls.append(("b", value)) or value + 2)
        self.assertEqual(interpretations, ["recipe"])
        self.assertEqual(first({"value": 1}), {"value": 2})
        self.assertEqual(second({"value": 1}), {"value": 3})
        self.assertEqual(calls, [("a", 1), ("b", 1)])


if __name__ == "__main__":
    unittest.main()
