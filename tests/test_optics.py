"""Behavioral contracts for LensPy's synchronous foundation.

Tests exercise values, laws on valid domains, effects observable by callers,
and the agreement of independently chosen execution backends.
"""

from __future__ import annotations

import copy
import random
import unittest
from dataclasses import dataclass, replace
from functools import partial
from types import MethodType

from lenspy import (
    Found,
    Hit,
    Miss,
    Missing,
    Ok,
    PAffineTraversal,
    PLens,
    PPrism,
    PTraversal,
    Read,
    Update,
    Valid,
    affine,
    custom_lens,
    custom_traversal,
    each_list,
    edit_with,
    item,
    lens,
    patch,
    prism,
)

BACKENDS = ("fast", "reference")


@dataclass(frozen=True)
class Address:
    city: str
    retained: list[str]


@dataclass(frozen=True)
class Person:
    age: int
    address: Address


def get_age(person: Person) -> int:
    return person.age


def put_age(person: Person, age: int) -> Person:
    return replace(person, age=age)


def identity(value: int) -> int:
    return value


def positive_match(value: int) -> Hit[int] | Miss[int]:
    return Hit(value) if value > 0 else Miss(value)


class OpticsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.age = lens(get_age, put_age, name="Person.age")
        self.person = Person(20, Address("Berlin", ["keep"]))

    def test_operations_are_reusable_callables(self) -> None:
        update = self.age.modify(lambda value: value + 1)
        reader = self.age.reader()
        self.assertIsInstance(update, Update)
        self.assertIsInstance(reader, Read)
        self.assertEqual(reader(self.person), 20)
        self.assertEqual(update(self.person).age, 21)
        self.assertEqual(update(replace(self.person, age=30)).age, 31)
        self.assertEqual([p.age for p in map(update, [self.person] * 2)], [21, 21])

    def test_lens_laws_for_dataclass_and_strict_existing_key(self) -> None:
        rng = random.Random(3781)
        for backend in BACKENDS:
            for _ in range(24):
                old, first, second = (rng.randrange(-100, 101) for _ in range(3))
                for optic, source in (
                    (self.age, replace(self.person, age=old)),
                    (item("age", int), {"age": old}),
                ):
                    with self.subTest(backend=backend, old=old, optic=repr(optic)):
                        self.assertEqual(optic.set(optic.view(source), backend=backend)(source), source)
                        self.assertEqual(optic.view(optic.set(first, backend=backend)(source)), first)
                        self.assertEqual(
                            optic.set(second, backend=backend)(optic.set(first, backend=backend)(source)),
                            optic.set(second, backend=backend)(source),
                        )

    def test_lens_updates_share_unselected_branches(self) -> None:
        updated = self.age.set(50)(self.person)
        self.assertEqual(self.person.age, 20)
        self.assertEqual(updated.age, 50)
        self.assertIs(updated.address, self.person.address)

    def test_reader_never_calls_rebuilder(self) -> None:
        events = []

        def get(source):
            events.append("get")
            return source["value"]

        def put(source, value):
            self.fail("Read called the rebuilder")

        optic = lens(get, put, name="observed.value")
        self.assertEqual(optic.view({"value": 3}), 3)
        self.assertEqual(optic.collect({"value": 3}), [3])
        self.assertEqual(optic.preview({"value": None}), Found(None))
        self.assertEqual(events, ["get", "get", "get"])

    def test_nested_random_updates_match_python_and_preserve_order(self) -> None:
        rng = random.Random(97312)
        optic = each_list(dict) >> item("numbers", list) >> each_list(int)
        for case in range(32):
            source = [
                {"numbers": [rng.randrange(-20, 21) for _ in range(rng.randrange(6))], "keep": []}
                for _ in range(rng.randrange(6))
            ]
            snapshot = copy.deepcopy(source)
            expected = [{**row, "numbers": [value * 3 + 1 for value in row["numbers"]]} for row in source]
            order = [value for row in source for value in row["numbers"]]
            for backend in BACKENDS:
                seen = []

                def change(value):
                    seen.append(value)
                    return value * 3 + 1

                with self.subTest(case=case, backend=backend):
                    result = optic.modify(change, backend=backend)(source)
                    self.assertEqual(result, expected)
                    self.assertEqual(source, snapshot)
                    self.assertEqual(seen, order)
                    self.assertEqual(optic.collect(source), order)
                    for before, after in zip(source, result, strict=True):
                        self.assertIs(before["keep"], after["keep"])

    def test_empty_traversal_preserves_identity_and_skips_action(self) -> None:
        optic = each_list(int)

        def forbidden(value):
            self.fail("An empty traversal ran a callback")

        for backend in BACKENDS:
            source = []
            self.assertIs(optic.modify(forbidden, backend=backend)(source), source)
        self.assertEqual(optic.collect([]), [])
        self.assertIsInstance(optic.preview([]), Missing)

    def test_type_changing_list_traversal(self) -> None:
        optic = each_list(int, str)
        for backend in BACKENDS:
            self.assertEqual(optic.modify(str, backend=backend)([1, 2, 3]), ["1", "2", "3"])

    def test_preview_short_circuits_before_later_getters(self) -> None:
        visited = []

        def get(value):
            visited.append(value)
            if value == 2:
                raise AssertionError("preview read beyond the first focus")
            return value

        observable = lens(get, lambda source, value: value, name="observable")
        optic = each_list(int) >> observable
        self.assertEqual(optic.preview([1, 2, 3]), Found(1))
        self.assertEqual(visited, [1])

    def test_missing_key_never_runs_action(self) -> None:
        optic = item("value", int)

        def forbidden(value):
            self.fail("A missing key ran a callback")

        for backend in BACKENDS:
            with self.assertRaises(KeyError):
                optic.modify(forbidden, backend=backend)({})
        with self.assertRaises(KeyError):
            optic.view({})

    def test_item_and_each_reject_unsupported_subclasses_before_action(self) -> None:
        class DictSubclass(dict):
            pass

        class ListSubclass(list):
            pass

        for backend in BACKENDS:
            for optic, value in ((item("x", int), DictSubclass(x=1)), (each_list(int), ListSubclass([1]))):
                called = []
                with self.assertRaises(TypeError):
                    optic.modify(lambda x: called.append(x) or x, backend=backend)(value)
                self.assertEqual(called, [])

    def test_exception_stops_callbacks_and_does_not_modify_source(self) -> None:
        source = [{"x": 1}, {"x": 2}, {"x": 3}]
        optic = each_list(dict) >> item("x", int)
        for backend in BACKENDS:
            seen = []

            def change(value):
                seen.append(value)
                if value == 2:
                    raise ValueError("stop")
                return value + 1

            with self.assertRaisesRegex(ValueError, "stop"):
                optic.modify(change, backend=backend)(source)
            self.assertEqual(seen, [1, 2])
            self.assertEqual(source, [{"x": 1}, {"x": 2}, {"x": 3}])

    def test_prism_miss_returns_residual_target_without_action_or_build(self) -> None:
        events = []

        def match(source: int) -> Hit[int] | Miss[str]:
            events.append("match")
            return Hit(source) if source > 0 else Miss("absent")

        def build(value: str) -> str:
            events.append("build")
            return f"present:{value}"

        optic = prism(match, build, name="PositiveText")
        for backend in BACKENDS:
            events.clear()
            operation = optic.modify(lambda value: events.append("action") or str(value), backend=backend)
            self.assertEqual(operation(-1), "absent")
            self.assertEqual(events, ["match"])
            events.clear()
            self.assertEqual(operation(3), "present:3")
            self.assertEqual(events, ["match", "action", "build"])
        events.clear()
        self.assertIsInstance(optic.preview(-1), Missing)
        self.assertEqual(optic.preview(3), Found(3))
        self.assertEqual(events, ["match", "match"])

    def test_prism_review_and_laws_on_matching_domain(self) -> None:
        def match(source):
            return Hit(source[1]) if source[0] == "some" else Miss(source)

        optic = prism(match, lambda value: ("some", value), name="SomeTuple")
        for value in (-2, 0, 7):
            built = optic.review(value)
            self.assertEqual(optic.preview(built), Found(value))
            self.assertEqual(optic.set(value)(built), built)

    def test_composed_prism_preserves_review_and_residual_target(self) -> None:
        outer = prism(
            lambda source: Hit(source[1]) if source[0] == "outer" else Miss(source),
            lambda value: ("outer", value),
            name="outer",
        )
        inner = prism(
            lambda source: Hit(source[1]) if source[0] == "inner" else Miss(("no-match", source[1])),
            lambda value: ("inner", value),
            name="inner",
        )
        composed = outer >> inner
        self.assertEqual(composed.review(5), ("outer", ("inner", 5)))
        self.assertEqual(composed.match(("outer", ("inner", 5))), Hit(5))
        self.assertEqual(
            composed.match(("outer", ("different", 5))),
            Miss(("outer", ("no-match", 5))),
        )
        for backend in BACKENDS:
            self.assertEqual(
                composed.modify(lambda value: value + 1, backend=backend)(("outer", ("different", 5))),
                ("outer", ("no-match", 5)),
            )

    def test_affine_retains_context_and_miss(self) -> None:
        def match(source):
            return Hit(source["value"]) if "value" in source else Miss(source)

        optic = affine(match, lambda source, value: {**source, "value": value}, name="optional-value")
        for backend in BACKENDS:
            missing = {"keep": []}
            self.assertIs(optic.modify(lambda x: x + 1, backend=backend)(missing), missing)
            present = {"value": 2, "keep": []}
            result = optic.modify(lambda x: x + 1, backend=backend)(present)
            self.assertEqual(result["value"], 3)
            self.assertIs(result["keep"], present["keep"])

    def test_composition_preserves_optic_capabilities(self) -> None:
        one = lens(identity, lambda source, value: value, name="identity")
        choice = prism(positive_match, identity, name="positive")
        optional = affine(positive_match, lambda source, value: value, name="optional")
        many = each_list(int)
        self.assertIsInstance(one >> one, PLens)
        self.assertIsInstance(choice >> choice, PPrism)
        self.assertIsInstance(one >> choice, PAffineTraversal)
        self.assertIsInstance(choice >> one, PAffineTraversal)
        self.assertIsInstance(optional >> one, PAffineTraversal)
        self.assertIsInstance(many >> one, PTraversal)
        self.assertIsInstance(many >> choice, PTraversal)

    def test_bound_access_and_prepared_read_operations(self) -> None:
        bound = self.age.bind(self.person)
        self.assertEqual(bound.view(), 20)
        self.assertEqual(bound.collect(), [20])
        self.assertEqual(bound.preview(), Found(20))
        self.assertEqual(bound.set(30).age, 30)
        self.assertEqual(bound.modify(lambda value: value + 2).age, 22)
        self.assertEqual(self.age.collector()(self.person), [20])
        self.assertEqual(self.age.previewer()(self.person), Found(20))

    def test_select_is_read_only_and_supports_folds(self) -> None:
        getter = self.age.select(lambda age: f"age:{age}")
        self.assertEqual(getter.view(self.person), "age:20")
        self.assertEqual(getter.as_callable()(self.person), "age:20")
        self.assertFalse(hasattr(getter, "modify"))
        folded = each_list(int).select(lambda value: value * 2)
        self.assertEqual(folded.collect([1, 2, 3]), [2, 4, 6])
        self.assertEqual(folded.preview([1, 2, 3]), Found(2))
        self.assertFalse(hasattr(folded, "modify"))

    def test_repr_does_not_execute_or_consume(self) -> None:
        events = []

        def source():
            events.append("consume")
            yield 3

        iterator = source()

        def get(value):
            events.append("get")
            return value

        def change(value):
            events.append("change")
            return value

        optic = lens(get, lambda source, value: value, name="identity")
        objects = [optic, optic.modify(change), optic.reader(), optic.collector(), optic.previewer(), optic.bind(iterator)]
        for value in objects:
            rendered = repr(value)
            self.assertTrue(rendered)
            self.assertNotIn(" object at 0x", rendered)
        self.assertEqual(events, [])
        iterator.close()

    def test_compile_preserves_descriptive_callable(self) -> None:
        prepared = self.age.modify(lambda value: value + 1)
        compiled = prepared.compile()
        self.assertIsInstance(compiled, Update)
        self.assertEqual(compiled(self.person).age, 21)
        self.assertIn("Person.age", repr(compiled))

    def test_repr_bounds_large_builtin_values(self) -> None:
        huge_integer = 10 ** 5000
        huge_text = "x" * 100_000
        optic = item(huge_integer, int)
        self.assertLess(len(repr(optic)), 240)
        self.assertIn("bits", repr(Found(huge_integer)))
        self.assertLess(len(repr(Found(huge_integer))), 160)
        self.assertLess(len(repr(Found(huge_text))), 160)
        self.assertLess(len(repr(Found(huge_text.encode()))), 160)

    def test_callable_description_does_not_read_custom_class_property(self) -> None:
        events = []

        class Callback:
            @property
            def __class__(self):
                events.append("class-property")
                raise RuntimeError("Do not read this property")

            def __call__(self, value):
                return value + 1

        update = item("x", int).modify(Callback())
        self.assertIn("Callback", repr(update))
        self.assertEqual(events, [])
        self.assertEqual(update({"x": 2}), {"x": 3})

    def test_data_description_does_not_compare_metaclasses(self) -> None:
        events = []

        class Meta(type):
            def __eq__(self, other):
                events.append("metaclass-equality")
                raise RuntimeError("Do not compare this class")

        class Value(metaclass=Meta):
            pass

        source = Value()
        optic = lens(lambda value: value, lambda source, value: value, name="identity")
        self.assertIn("Value", repr(Found(source)))
        self.assertIn("Value", repr(optic.bind(source)))
        self.assertEqual(events, [])

    def test_custom_lens_uses_existing_algebra_in_all_interpreters(self) -> None:
        def recipe(p, body):
            return p.dimap(
                lambda source: (source["x"], source),
                lambda pair: {**pair[1], "x": pair[0]},
                p.first(body),
            )

        custom = custom_lens(recipe, name="virtual-x")
        optic = each_list(dict) >> custom
        source = [{"x": 1, "keep": []}, {"x": 2, "keep": []}]
        self.assertEqual(optic.collect(source), [1, 2])
        self.assertEqual(optic.preview(source), Found(1))
        for backend in BACKENDS:
            result = optic.modify(lambda value: value + 10, backend=backend)(source)
            self.assertEqual([row["x"] for row in result], [11, 12])
            self.assertIs(result[0]["keep"], source[0]["keep"])

    def test_custom_wander_preserves_order_and_read_short_circuit(self) -> None:
        def walk(app, action, source):
            right = action(source[1])
            left = action(source[0])
            return app.lift2(lambda b_right, b_left: (b_left, b_right), right, left)

        optic = custom_traversal(lambda p, body: p.wander(walk, body), name="right-first-pair")
        self.assertEqual(optic.collect((2, 3)), [3, 2])
        self.assertEqual(optic.preview((2, 3)), Found(3))
        for backend in BACKENDS:
            seen = []

            def change(value):
                seen.append(value)
                return value * 10

            self.assertEqual(optic.modify(change, backend=backend)((2, 3)), (20, 30))
            self.assertEqual(seen, [3, 2])

    def test_deep_callable_wrappers_have_bounded_repr(self) -> None:
        seen: list[int] = []

        def increment(value: int) -> int:
            seen.append(value)
            return value + 1

        def checked_increment(value: int) -> Ok[int]:
            return Ok(increment(value))

        plain = partial(increment)
        checked = partial(checked_increment)
        for _ in range(1100):
            # An instance attribute prevents flattening on the next iteration.
            plain.marker = checked.marker = True
            plain = partial(plain)
            checked = partial(checked)

        count = item("count", int)
        operation = count.modify(plain)
        checked_operation = count.modify_result(checked)
        for prepared in (operation, checked_operation):
            description = repr(prepared)
            self.assertIn("partial(", description)
            self.assertIn("...", description)
            self.assertLess(len(description), 180)
        self.assertEqual(seen, [])

    def test_function_metadata_is_bounded_without_running_callbacks(self) -> None:
        seen: list[int] = []

        def increment(value: int) -> int:
            seen.append(value)
            return value + 1

        def checked(value: int) -> Ok[int]:
            return Ok(increment(value))

        def validated(value: int) -> Valid[int]:
            return Valid(increment(value))

        def bound_increment(_owner: object, value: int) -> int:
            return increment(value)

        def bound_checked(_owner: object, value: int) -> Ok[int]:
            return checked(value)

        def bound_validated(_owner: object, value: int) -> Valid[int]:
            return validated(value)

        functions = (
            increment, checked, validated,
            bound_increment, bound_checked, bound_validated,
        )
        owner = object()
        callbacks = (
            (increment, checked, validated),
            (
                MethodType(bound_increment, owner),
                MethodType(bound_checked, owner),
                MethodType(bound_validated, owner),
            ),
        )
        count = item("count", int)
        for module, name in (("m" * 100_000, "callback"), ("tests", "q" * 100_000)):
            for function in functions:
                function.__module__ = module
                function.__qualname__ = name
            for plain, result, validation in callbacks:
                change = edit_with(count, plain)
                for prepared in (
                    count.modify(plain),
                    count.modify_result(result),
                    count.modify_validated(validation),
                    change,
                    patch(change),
                    count.reader().then(plain),
                ):
                    description = repr(prepared)
                    self.assertIn("...", description)
                    self.assertLess(len(description), 220)
        self.assertEqual(seen, [])


if __name__ == "__main__":
    unittest.main()
