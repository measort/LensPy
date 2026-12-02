"""Differential contracts for indexed BinderP, including staging boundaries."""

from __future__ import annotations

import sys
import unittest
from dataclasses import dataclass, replace
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lenspy import Hit, Miss, custom_lens, custom_traversal, each_list, item
from lenspy._engine import FastP, ProfunctorP
from st6 import prepare_optic as prepare_st6
from st4_binder import (
    BinderP,
    Trusted,
    focus,
    prepare_binder,
    trusted_at_index,
    trusted_each_list,
    trusted_item,
    trusted_lens,
    trusted_prism,
)
from st4_binder_types import mutate_empty_result


@dataclass(frozen=True)
class In[A]:
    data: A
    tag: object


@dataclass(frozen=True)
class Out[B]:
    data: B
    tag: object


def box(events):
    def get(source):
        events.append(("get", source.data))
        return source.data

    def put(source, value):
        events.append(("put", value))
        return Out(value, source.tag)

    return trusted_lens(get, put, name="box")


class ViaFundamentals(BinderP[int, str]):
    """Exercise the public recipes through their actual reference derivations."""

    lens = ProfunctorP.lens
    prism = ProfunctorP.prism
    each_list = ProfunctorP.each_list


class IndexedBinderTests(unittest.TestCase):
    def test_mutating_empty_type_changed_result_is_visible_through_source(self):
        for indexed in (False, True):
            with self.subTest(indexed=indexed):
                source, target = mutate_empty_result(indexed)
                self.assertIs(source, target)
                self.assertIs(type(source[0]), str)
                self.assertEqual(source[0], "inserted after execution")

    def test_composed_type_changes_and_effect_schedule(self):
        events = []
        tag = object()
        for outer, inner, source, result, trace in (
            (
                box(events),
                box(events),
                In(In(1, tag), tag),
                Out(Out("1", tag), tag),
                [
                    ("get", In(1, tag)),
                    ("get", 1),
                    ("cb", 1),
                    ("put", "1"),
                    ("put", Out("1", tag)),
                ],
            ),
            (
                box(events),
                trusted_each_list(int, str),
                In([1, 2], tag),
                Out(["1", "2"], tag),
                [("get", [1, 2]), ("cb", 1), ("cb", 2), ("put", ["1", "2"])],
            ),
            (
                trusted_each_list(In, Out),
                box(events),
                [In(1, tag), In(2, tag)],
                [Out("1", tag), Out("2", tag)],
                [
                    ("get", 1),
                    ("cb", 1),
                    ("put", "1"),
                    ("get", 2),
                    ("cb", 2),
                    ("put", "2"),
                ],
            ),
        ):
            with self.subTest(outer=outer.optic, inner=inner.optic):
                combined = outer >> inner

                def cb(v):
                    events.append(("cb", v))
                    return str(v)

                expected = combined.optic.modify(cb)
                staged = prepare_binder(combined).bind(cb)
                nested = outer.optic.modify(inner.optic.modify(cb))
                derived = combined.optic._recipe(ViaFundamentals(FastP()), focus)(cb)
                self.assertEqual(repr(staged), repr(expected))
                self.assertFalse(events)
                for update in (expected, staged, nested, derived):
                    self.assertEqual(update(source), result)
                    self.assertEqual(events, trace)
                    events.clear()

    def test_product_and_sum_residual_types_and_wander_commute_with_evaluation(self):
        fast = FastP()
        algebra = BinderP[int, str](fast)
        marker = object()
        trace = []

        def cb(value):
            trace.append(value)
            return str(value)

        def walk(app, body, xs):
            left, right = xs
            return app.lift2(lambda a, b: [a, b], body(left), body(right))

        def before(data):
            return data["x"]

        def after(text):
            return text, marker

        # Inner runner has type dict -> tuple while the bound callback is int -> str.
        inner = algebra.dimap(before, after, focus)
        arrow = fast.dimap(before, after, cb)
        for method, arg, expected_trace in (
            ("first", ({"x": 5}, marker), [5]),
            ("right", Hit({"x": 5}), [5]),
            ("right", Miss(marker), []),
            ("wander", ({"x": 5}, {"x": 6}), [5, 6]),
        ):
            with self.subTest(method=method, arg=arg):
                extra = (walk,) if method == "wander" else ()
                lifted = getattr(algebra, method)(*extra, inner)(cb)
                ordinary = getattr(fast, method)(*extra, arrow)
                trace.clear()
                actual = lifted(arg)
                self.assertEqual(trace, expected_trace)
                trace.clear()
                self.assertEqual(actual, ordinary(arg))
                self.assertEqual(trace, expected_trace)
                if method == "first":
                    self.assertIs(actual[1], marker)
                if isinstance(arg, Miss):
                    self.assertIs(actual, arg)

        def identity(x):
            return x

        self.assertEqual(
            algebra.dimap(identity, identity, inner)(cb)({"x": 7}), arrow({"x": 7})
        )
        nested = algebra.dimap(lambda d: d[0], lambda pair: pair[0], inner)
        single = algebra.dimap(lambda d: before(d[0]), lambda v: after(v)[0], focus)
        self.assertEqual(nested(cb)([{"x": 7}]), single(cb)([{"x": 7}]))
        with self.assertRaisesRegex(TypeError, "Hit.*Miss"):
            algebra.right(focus)(cb)(42)

    def test_prism_with_lens_and_traversal_preserves_typed_miss_target(self):
        missing = object()
        marker = object()
        events = []

        def match(source):
            events.append("match")
            return Hit(source.data) if isinstance(source, In) else Miss(missing)

        def build(value):
            events.append("build")
            return Out(value, marker)

        outer = trusted_prism(match, build, name="case")
        for inner, value, result in (
            (box(events), In(4, marker), Out("4", marker)),
            (trusted_each_list(int, str), [4, 5], ["4", "5"]),
        ):
            combined = outer >> inner

            def cb(n):
                events.append(("cb", n))
                return str(n)

            expected = combined.optic.modify(cb)
            actual = prepare_binder(combined).bind(cb)
            derived = combined.optic._recipe(ViaFundamentals(FastP()), focus)(cb)
            self.assertEqual(repr(actual), repr(expected))
            self.assertFalse(events)
            for source in (In(value, marker), None):
                reference = expected(source)
                trace = events.copy()
                events.clear()
                obtained = actual(source)
                self.assertEqual(events, trace)
                events.clear()
                self.assertEqual(derived(source), obtained)
                self.assertEqual(events, trace)
                events.clear()
                if source is None:
                    self.assertIs(obtained, missing)
                    self.assertIs(reference, missing)
                    self.assertEqual(trace, ["match"])
                else:
                    self.assertEqual(obtained, Out(result, marker))
                    self.assertEqual(obtained, reference)

    def test_copy_identity_exact_containers_and_late_copy(self):
        optic = (
            trusted_item("rows", list)
            >> trusted_each_list(dict)
            >> trusted_item("value", int)
        )
        for bind in (optic.optic.modify, prepare_binder(optic).bind):
            metadata = object()
            row = {"value": 2, "untouched": metadata}
            src = {"rows": [row], "untouched": metadata}

            def cb(value):
                row["late"] = metadata
                return value

            output = bind(cb)(src)
            self.assertIsNot(output, src)
            self.assertIsNot(output["rows"], src["rows"])
            self.assertIsNot(output["rows"][0], row)
            self.assertIs(output["rows"][0]["late"], metadata)
            self.assertIs(output["rows"][0]["untouched"], metadata)
            self.assertIs(output["untouched"], metadata)
            empty = {"rows": []}
            self.assertIs(bind(cb)(empty)["rows"], empty["rows"])
            with self.assertRaisesRegex(TypeError, "plain list"):
                bind(cb)({"rows": ()})
            with self.assertRaisesRegex(KeyError, "value"):
                bind(cb)({"rows": [{}]})

        index = trusted_at_index(0, list) >> trusted_at_index(1, int)
        self.assertEqual(prepare_binder(index).bind(abs)([[2, -3]]), [[2, 3]])

    def test_first_exception_identity_no_later_getters_and_reuse(self):
        events = []
        tag = object()
        outer = trusted_each_list(In, Out)
        optic = outer >> box(events)
        failure = ValueError("stop")
        src = [In(1, tag), In(2, tag), In(3, tag)]

        def cb(value):
            events.append(("cb", value))
            if value == 2:
                raise failure
            return str(value)

        for bind in (optic.optic.modify, prepare_binder(optic).bind):
            update = bind(cb)
            with self.assertRaises(ValueError) as caught:
                update(src)
            self.assertIs(caught.exception, failure)
            self.assertEqual(
                events, [("get", 1), ("cb", 1), ("put", "1"), ("get", 2), ("cb", 2)]
            )
            self.assertEqual(src, [In(1, tag), In(2, tag), In(3, tag)])
            events.clear()
            self.assertEqual(update([In(3, tag)]), [Out("3", tag)])
            events.clear()

    def test_recursive_execution_and_rebinding_inside_callback(self):
        optic = trusted_each_list(int, str)
        prepared = prepare_binder(optic)
        for bind in (optic.optic.modify, prepared.bind):
            trace = []
            other = bind(lambda n: trace.append(("other", n)) or f"#{n}")

            def cb(n):
                trace.append(("outer", n))
                if n == 2:
                    self.assertEqual(outer([1]), ["1"])
                    self.assertEqual(other([3]), ["#3"])
                    self.assertEqual(bind(hex)([4]), ["0x4"])
                return str(n)

            outer = bind(cb)
            self.assertEqual(outer([2, 5]), ["2", "5"])
            self.assertEqual(other([6]), ["#6"])
            self.assertEqual(
                trace,
                [("outer", 2), ("outer", 1), ("other", 3), ("outer", 5), ("other", 6)],
            )

    def test_effectful_and_forged_recipes_rejected_without_inspection(self):
        effects = []

        def recipe(p, body):
            effects.append(body)
            return p.item("value", body)

        custom = custom_lens(recipe, name="item('value')")
        forged = replace(item("value", int), _recipe=recipe)
        inner = custom_traversal(recipe, name="each_list()")
        nested = each_list(dict) >> custom
        for optic in (custom, inner, forged, nested):
            with self.assertRaisesRegex(TypeError, "witness"):
                prepare_binder(optic)
            with self.assertRaisesRegex(TypeError, "witness"):
                trusted_item("x", dict) >> optic
            with self.assertRaisesRegex(TypeError, "factories"):
                Trusted(object(), optic)
        self.assertEqual(effects, [])
        for cb in (abs, str):
            nested.modify(cb)
        self.assertEqual(effects, [abs, str])

        # A side-effect-free recipe may still inspect the actual leaf callback.
        # Replacing it with focus at preparation would select a different path.
        selective = custom_lens(
            lambda p, body: p.item("a" if body is abs else "b", body), name="select"
        )
        with self.assertRaises(TypeError):
            prepare_binder(selective)
        self.assertEqual(
            prepare_st6(selective, assume_pure_recipe=True).bind(abs)(
                {"a": -1, "b": -2}
            ),
            {"a": -1, "b": 2},
        )
        self.assertEqual(selective.modify(abs)({"a": -1, "b": -2}), {"a": 1, "b": -2})
