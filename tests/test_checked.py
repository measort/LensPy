"""Located failures and profunctor interpretation behavior."""

import unittest
from itertools import product
from types import MethodType

from lenspy import (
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
    item,
    lens,
    prism,
)
from lenspy._checked import Run, _Abort, _CheckedApp, _CheckedP


def success(value):
    return Ok(value + 1)


class CheckedTests(unittest.TestCase):
    def test_invalid_owns_a_nonempty_tuple_of_issues(self):
        issue = ValidationFailure("bad")
        original = [issue]
        invalid = Invalid(original)
        original.clear()
        self.assertIs(type(invalid.errors), tuple)
        self.assertEqual(invalid.errors, (issue,))
        self.assertEqual(each_list(int).modify_validated(lambda _: invalid)([1]), Invalid((
            ValidationFailure("bad", (Segment("index", 0),)),
        )))

        class PretendsNonempty(tuple):
            def __bool__(self):
                return True

        with self.assertRaisesRegex(ValueError, "at least one issue"):
            Invalid(PretendsNonempty())

    def test_empty_explicit_rejection_cannot_become_success(self):
        rejection = ValidationRejected(ValidationFailure("bad"))
        rejection.failures = ()

        def reject(_):
            raise rejection

        for prepare in (each_list(int).modify_result, each_list(int).modify_validated):
            with self.assertRaisesRegex(ValueError, "at least one issue"):
                prepare(reject)([1])

    def test_interpreter_diagnostics_are_passive_and_bounded(self):
        class Key:
            def __repr__(self):
                raise AssertionError("called business key repr")

        path = (Segment("key", Key()),) * 100
        issue = ValidationFailure("failure" * 1000, path)
        state = Run(accumulate=True)
        state.issues.extend([issue] * 100)
        diagnostics = (
            repr(state),
            repr(_CheckedApp(state, path)),
            repr(_CheckedP(require_match=True)),
            repr(_Abort(issue)),
        )
        self.assertIn("accumulate=True", diagnostics[0])
        self.assertIn("issues=100", diagnostics[0])
        self.assertIn("...", diagnostics[1])
        self.assertIn("require_match=True", diagnostics[2])
        for description in diagnostics:
            self.assertLess(len(description), 1500)
            self.assertNotIn("object at 0x", description)

    def test_short_circuit_skips_later_lookup_callback_and_rebuild(self):
        calls = []

        def get(row):
            calls.append(("get", row["n"]))
            return row["n"]

        def put(row, n):
            calls.append(("put", n))
            return {**row, "n": n}

        def update(n):
            calls.append(("update", n))
            return Err(ValidationFailure("blocked")) if n == 2 else Ok(n + 10)

        rows = [{"n": 1}, {"n": 2}, {}]
        traversal = each_list(dict) >> lens(get, put, name="n")
        prepared = traversal.modify_result(update)
        self.assertIs(prepared.compile(), prepared)
        self.assertEqual(
            prepared(rows),
            Err(
                ValidationFailure(
                    "blocked", (Segment("index", 1), Segment("optic", "n"))
                )
            ),
        )
        self.assertEqual(
            calls, [("get", 1), ("update", 1), ("put", 11), ("get", 2), ("update", 2)]
        )
        self.assertEqual(rows, [{"n": 1}, {"n": 2}, {}])
        self.assertEqual(prepared([{"n": 3}]), Ok([{"n": 13}]))

    def test_missing_key_index_and_wrong_shape_are_distinct(self):
        focus = each_list(dict) >> item("values", list) >> at_index(1, int)
        original = [{"values": [1, 2]}, {"values": []}, {}]
        calls = []

        def update(value):
            calls.append(value)
            return Valid(value + 1)

        self.assertEqual(
            focus.modify_validated(update)(original),
            Invalid(
                (
                    MissingStructure(
                        (
                            Segment("index", 1),
                            Segment("key", "values"),
                            Segment("index", 1),
                        )
                    ),
                    MissingStructure((Segment("index", 2), Segment("key", "values"))),
                )
            ),
        )
        self.assertEqual(calls, [2])
        self.assertEqual(original, [{"values": [1, 2]}, {"values": []}, {}])
        with self.assertRaises(TypeError):
            focus.modify_validated(update)([{"values": (1, 2)}])
        with self.assertRaises(KeyError):
            item("values", list).set([])({})
        with self.assertRaises(IndexError):
            at_index(1, int).view([])

    def test_nonmatch_default_keeps_residual_and_strict_names_branch(self):
        calls = []

        def match(n):
            calls.append(("match", n))
            return Hit(n) if n > 0 else Miss(f"residual:{n}")

        def build(text):
            calls.append(("build", text))
            return f"matched:{text}"

        branch = each_list(int, str) >> prism(match, build, name="positive")
        self.assertEqual(
            branch.modify_result(lambda n: Ok(str(n)))([1, -1]),
            Ok(["matched:1", "residual:-1"]),
        )
        self.assertEqual(calls, [("match", 1), ("build", "1"), ("match", -1)])
        calls.clear()
        self.assertEqual(
            branch.modify_result(lambda n: Ok(str(n)), require_match=True)([-1, 2]),
            Err(NonMatch((Segment("index", 0), Segment("optic", "positive")))),
        )
        self.assertEqual(calls, [("match", -1)])
        self.assertEqual(
            branch.modify_validated(lambda n: Valid(str(n)), require_match=True)(
                [-1, -2]
            ),
            Invalid(
                tuple(
                    NonMatch((Segment("index", i), Segment("optic", "positive")))
                    for i in range(2)
                )
            ),
        )

    def test_none_focus_and_nested_prism_residual(self):
        outer = prism(lambda value: Hit(value[0]), lambda value: (value,), name="outer")
        inner = prism(
            lambda value: Hit(None) if value == "match" else Miss("residue"),
            lambda value: value,
            name="inner",
        )
        update = (outer >> inner).modify_result(lambda value: Ok(value))
        self.assertEqual(update(("match",)), Ok((None,)))
        self.assertEqual(update(("miss",)), Ok(("residue",)))

    def test_accumulation_keeps_issue_order_and_prefixes_relative_locations(self):
        calls = []
        issue = ValidationFailure("too small", (Segment("field", "lower"),), "range")

        def put(row, value):
            calls.append(("put", value))
            if value == 4:
                raise ValidationRejected(
                    ValidationFailure("too big"), ValidationFailure("not even")
                )
            return {"value": value}

        def update(value):
            calls.append(("update", value))
            if value == 1:
                return Invalid((issue, ValidationFailure("other")))
            return Valid(value + 1)

        sought = affine(
            lambda value: Hit(value) if value else Miss(value),
            lambda _, value: value,
            name="nonzero",
        )
        focus = (
            each_list(dict)
            >> lens(lambda row: row["value"], put, name="value")
            >> sought
        )
        parent = Segment("optic", "value")
        branch = Segment("optic", "nonzero")
        self.assertEqual(
            focus.modify_validated(update, require_match=True)(
                [{"value": 1}, {"value": 0}, {"value": 3}, {"value": 2}]
            ),
            Invalid(
                (
                    ValidationFailure(
                        "too small",
                        (
                            Segment("index", 0),
                            parent,
                            branch,
                            Segment("field", "lower"),
                        ),
                        "range",
                    ),
                    ValidationFailure("other", (Segment("index", 0), parent, branch)),
                    NonMatch((Segment("index", 1), parent, branch)),
                    ValidationFailure("too big", (Segment("index", 2),)),
                    ValidationFailure("not even", (Segment("index", 2),)),
                )
            ),
        )
        self.assertEqual(
            calls, [("update", 1), ("update", 3), ("put", 4), ("update", 2), ("put", 3)]
        )

    def test_expected_exception_and_unrelated_exceptions(self):
        first = ValidationFailure("validation")
        second = ValidationFailure("more")

        def reject(_):
            raise ValidationRejected(first, second)

        path = (Segment("index", 0),)
        numbers = each_list(int)
        self.assertEqual(
            numbers.modify_result(reject)([1, 2]),
            Err(ValidationFailure("validation", path)),
        )
        self.assertEqual(
            numbers.modify_validated(reject)([1]),
            Invalid(
                (ValidationFailure("validation", path), ValidationFailure("more", path))
            ),
        )

        bug = KeyError("bug")

        def crash(*_):
            raise bug

        class HostileKey:
            __hash__ = crash

        broken_get = lens(crash, lambda _, new: new, name="get")
        broken_put = lens(lambda value: value, crash, name="put")
        operations = (
            item(HostileKey(), int).modify_result(Ok),
            numbers.modify_validated(crash),
            broken_get.modify_result(Ok),
            broken_put.modify_validated(Valid),
            prism(crash, int, name="match").modify_result(Ok),
        )
        for operation, source in zip(operations, ({}, [1, 2], 1, 1, 1), strict=True):
            with (
                self.subTest(operation=operation),
                self.assertRaises(KeyError) as raised,
            ):
                operation(source)
            self.assertIs(raised.exception, bug)
        with self.assertRaises(TypeError):
            numbers.modify_result(lambda value: value)([1])
        with self.assertRaises(ValueError):
            Invalid(())

    def test_custom_eager_wander_short_circuits_and_accumulates(self):
        visits, rebuilt = [], []

        def walk(app, effect, source):
            def finish(values):
                rebuilt.append(tuple(values))
                return tuple(values)

            result = app.pure(())
            for value in source:
                visits.append(value)
                result = app.lift2(
                    lambda values, new: (*values, new), result, effect(value)
                )
            return app.map(finish, result)

        custom = custom_traversal(lambda p, body: p.wander(walk, body), name="walk")
        invalid = ValidationFailure("bad")
        self.assertEqual(
            custom.modify_result(
                lambda value: Err(invalid) if value == 2 else Ok(value)
            )((1, 2, 3)),
            Err(ValidationFailure("bad", (Segment("visit", 1),))),
        )
        self.assertEqual(visits, [1, 2])
        visits.clear()
        self.assertEqual(
            custom.modify_validated(
                lambda value: Valid(value) if value == 1 else Invalid((invalid,))
            )((1, 2, 3)),
            Invalid(
                (
                    ValidationFailure("bad", (Segment("visit", 1),)),
                    ValidationFailure("bad", (Segment("visit", 2),)),
                )
            ),
        )
        self.assertEqual(visits, [1, 2, 3])
        self.assertEqual(rebuilt, [])
        self.assertEqual(
            custom.modify_validated(lambda value: Valid(2 * value))((1, 2)),
            Valid((2, 4)),
        )
        self.assertEqual(rebuilt, [(2, 4)])

    def test_custom_product_choice_and_output_validation(self):
        def reject(pair):
            raise ValidationRejected(
                ValidationFailure("product", (Segment("index", 1),))
            )

        paired = custom_lens(
            lambda p, body: p.dimap(tuple, reject, p.first(body)), name="pair"
        )
        self.assertEqual(
            paired.modify_result(success)((1, "unchanged")),
            Err(ValidationFailure("product", (Segment("index", 1),))),
        )
        selected = custom_affine(lambda p, body: p.right(body), name="choice")
        self.assertEqual(selected.modify_result(success)(Hit(1)), Ok(Hit(2)))
        self.assertEqual(
            selected.modify_result(success)(Miss("keep")), Ok(Miss("keep"))
        )
        self.assertEqual(
            selected.modify_validated(Valid, require_match=True)(Miss("keep")),
            Invalid((NonMatch(()),)),
        )

    def test_checked_success_matches_both_plain_interpreters(self):
        optic = each_list(dict) >> item("n", int)
        for size in range(4):
            for values in product((-1, 0, 1), repeat=size):
                source = [{"n": n, "shared": 10} for n in values]
                plain = optic.modify(lambda n: n + 1)(source)
                self.assertEqual(
                    plain, optic.modify(lambda n: n + 1, backend="reference")(source)
                )
                self.assertEqual(optic.modify_result(success)(source), Ok(plain))
                self.assertEqual(
                    optic.modify_validated(lambda n: Valid(n + 1))(source), Valid(plain)
                )
        converted = each_list(int, str)
        empty = []
        self.assertIs(
            converted.modify_result(lambda value: Ok(str(value)))(empty).value, empty
        )
        self.assertIs(
            converted.modify_validated(lambda value: Valid(str(value)))(empty).value,
            empty,
        )
        self.assertEqual(
            converted.modify_result(lambda value: Ok(str(value)))([3, 4]),
            Ok(["3", "4"]),
        )

    def test_repr_never_calls_payloads_metadata_or_user_callbacks(self):
        class Label(str):
            def __len__(self):
                raise AssertionError("user-defined length")

            def __str__(self):
                raise AssertionError("user-defined str")

        class HostileMeta(type):
            @property
            def __module__(self):
                raise AssertionError("metaclass descriptor")

        class Payload(metaclass=HostileMeta):
            def __repr__(self):
                raise AssertionError("user-defined repr")

        class Operation:
            @property
            def __module__(self):
                raise AssertionError("callable descriptor")

            def __call__(self, *_):
                raise AssertionError("executed callback")

        data = Payload()
        operation = MethodType(Operation(), object())
        focus = lens(operation, operation, name=Label("safe"))
        self.assertEqual(repr(focus), "Lens(safe)")
        for described in (
            repr(focus.modify_result(operation)),
            repr(focus.modify_validated(operation)),
            repr(Ok(data)),
            repr(Valid(data)),
            repr(Err(MissingStructure((Segment("key", data),)))),
            repr(Invalid((ValidationFailure(Label("unsafe string")),))),
        ):
            self.assertIsInstance(described, str)
