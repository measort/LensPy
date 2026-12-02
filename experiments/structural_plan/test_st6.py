"""Compare backend-parametric prepared binders with ordinary Updates."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lenspy import Hit, Miss, affine, custom_lens, each_list, item, prism
from st6 import prepare_optic


class BackendParametricBinderTests(unittest.TestCase):
    def test_requires_explicit_recipe_purity_and_known_backend(self):
        optic = item("value", int)
        with self.assertRaisesRegex(ValueError, "assume_pure_recipe"):
            prepare_optic(optic)
        with self.assertRaisesRegex(ValueError, "unknown backend"):
            prepare_optic(optic, backend="unknown", assume_pure_recipe=True)

    def test_nested_item_each_list_matches_both_backends(self):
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
        for backend in ("fast", "reference"):
            with self.subTest(backend=backend):
                prepared = prepare_optic(
                    optic, backend=backend, assume_pure_recipe=True
                )
                events = []
                callback = lambda value: events.append(value) or value + 1
                actual = prepared.bind(callback)
                expected = optic.modify(callback, backend=backend)
                self.assertEqual(actual.backend, backend)
                self.assertEqual(repr(actual), repr(expected))
                self.assertEqual(actual(source), expected(source))
                self.assertEqual(events, [1, 2, 3, 1, 2, 3])
                self.assertEqual(source["groups"][0]["rows"][0]["value"], 1)

    def test_empty_and_type_changing_traversals(self):
        for backend in ("fast", "reference"):
            empty = []
            prepared = prepare_optic(
                each_list(int), backend=backend, assume_pure_recipe=True
            )
            self.assertIs(prepared.bind(lambda value: value + 1)(empty), empty)

            changing = prepare_optic(
                each_list(int, str), backend=backend, assume_pure_recipe=True
            )
            self.assertEqual(changing.bind(str)([1, 2]), ["1", "2"])

    def test_prism_and_affine_match_and_miss(self):
        positive = prism(
            lambda value: Hit(value) if value > 0 else Miss(f"miss:{value}"),
            lambda value: f"hit:{value}",
            name="positive",
        )
        maybe = affine(
            lambda source: Hit(source["value"]) if "value" in source else Miss(source),
            lambda source, value: {**source, "value": value},
            name="maybe.value",
        )
        for backend in ("fast", "reference"):
            with self.subTest(backend=backend):
                p = prepare_optic(positive, backend=backend, assume_pure_recipe=True)
                update = p.bind(lambda value: value + 1)
                expected = positive.modify(lambda value: value + 1, backend=backend)
                self.assertEqual(update(2), expected(2))
                self.assertEqual(update(-2), expected(-2))

                a = prepare_optic(maybe, backend=backend, assume_pure_recipe=True)
                update_a = a.bind(lambda value: value * 2)
                expected_a = maybe.modify(lambda value: value * 2, backend=backend)
                self.assertEqual(update_a({"value": 3}), expected_a({"value": 3}))
                missing = {"other": True}
                self.assertIs(update_a(missing), missing)

    def test_custom_recipe_uses_the_selected_delegate(self):
        optic = custom_lens(
            lambda p, body: p.lens(
                lambda source: source["payload"],
                lambda source, value: {**source, "payload": value},
                body,
            ),
            name="custom.payload",
        )
        for backend in ("fast", "reference"):
            prepared = prepare_optic(optic, backend=backend, assume_pure_recipe=True)
            actual = prepared.bind(str)
            expected = optic.modify(str, backend=backend)
            self.assertEqual(actual({"payload": 42}), expected({"payload": 42}))

    def test_exception_and_callback_order_match_backend(self):
        optic = each_list(dict) >> item("value", int)
        source = [{"value": 1}, {"value": 2}, {"value": 3}]
        failure = RuntimeError("stop")
        for backend in ("fast", "reference"):
            events = []

            def callback(value):
                events.append(value)
                if value == 2:
                    raise failure
                return value + 10

            prepared = prepare_optic(optic, backend=backend, assume_pure_recipe=True)
            actual = prepared.bind(callback)
            expected = optic.modify(callback, backend=backend)
            traces = []
            for update in (actual, expected):
                events.clear()
                with self.assertRaises(RuntimeError) as raised:
                    update(source)
                self.assertIs(raised.exception, failure)
                traces.append(events.copy())
            self.assertEqual(traces[0], traces[1])
            self.assertEqual(traces[0], [1, 2])
        self.assertEqual(source, [{"value": 1}, {"value": 2}, {"value": 3}])

    def test_recipe_interpreted_once_per_backend_but_callback_is_per_binding(self):
        for backend in ("fast", "reference"):
            interpretations = []
            optic = custom_lens(
                lambda p, body: interpretations.append("recipe") or p.item("value", body),
                name="counted",
            )
            prepared = prepare_optic(
                optic, backend=backend, assume_pure_recipe=True
            )
            self.assertEqual(interpretations, ["recipe"])
            first = prepared.bind(lambda value: value + 1)
            second = prepared.bind(lambda value: value + 2)
            self.assertEqual(interpretations, ["recipe"])
            self.assertEqual(first({"value": 1}), {"value": 2})
            self.assertEqual(second({"value": 1}), {"value": 3})


if __name__ == "__main__":
    unittest.main()
