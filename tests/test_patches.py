"""Patch ordering, grouping and failure isolation."""

import unittest
from dataclasses import dataclass
from typing import ClassVar

from lenspy import (
    Err,
    Invalid,
    MissingStructure,
    Ok,
    Segment,
    Valid,
    ValidationFailure,
    ValidationRejected,
    at_index,
    dataclass_field,
    edit,
    edit_with,
    field,
    item,
    lens,
    patch,
)
from lenspy._patches import Slot, _Node


@dataclass(frozen=True, slots=True)
class Window:
    lower: int
    upper: int
    constructions: ClassVar[list[tuple[int, int]]] = []

    def __post_init__(self) -> None:
        self.constructions.append((self.lower, self.upper))
        if self.upper - self.lower != 10:
            raise ValidationRejected(
                ValidationFailure("width must be ten", code="width")
            )


@dataclass(frozen=True)
class Record:
    left: Window
    right: Window
    kept: Window
    tag: str
    constructions: ClassVar[list[tuple[int, int, str]]] = []

    def __post_init__(self) -> None:
        self.constructions.append((self.left.lower, self.right.lower, self.tag))


LOWER = field(dataclass_field(Window, "lower", int))
UPPER = field(dataclass_field(Window, "upper", int))
LEFT = field(dataclass_field(Record, "left", Window))
RIGHT = field(dataclass_field(Record, "right", Window))
TAG = field(dataclass_field(Record, "tag", str))


class PatchTests(unittest.TestCase):
    def setUp(self):
        Window.constructions.clear()
        Record.constructions.clear()

    def test_plan_diagnostics_do_not_expand_keys_callbacks_or_child_trees(self):
        class BusinessObject:
            def __repr__(self):
                raise AssertionError("called business repr")

            def __call__(self, *_):
                raise AssertionError("called business callback")

        key, callback = BusinessObject(), BusinessObject()
        segment = Segment("key", key)
        slot = Slot(segment, callback, callback)
        node = _Node(0, (segment,) * 100, rebuild=callback)
        for _ in range(100):
            node.children[BusinessObject()] = node
        descriptions = (repr(slot), repr(node))
        self.assertIn("Segment(", descriptions[0])
        self.assertIn("children=100", descriptions[1])
        self.assertIn("...", descriptions[1])
        for description in descriptions:
            self.assertLess(len(description), 1500)
            self.assertNotIn("object at 0x", description)

    def test_siblings_validate_only_final_candidate(self):
        source = Window(10, 20)
        Window.constructions.clear()
        with self.assertRaises(ValidationRejected):
            LOWER.set(30)(source)
        with self.assertRaises(ValidationRejected):
            UPPER.set(40)(source)
        self.assertEqual(Window.constructions, [(30, 20), (10, 40)])

        Window.constructions.clear()
        result = patch(edit(LOWER, 30), edit(UPPER, 40))(source)
        self.assertIsInstance(result, Valid)
        self.assertEqual((result.value.lower, result.value.upper), (30, 40))
        self.assertEqual((source.lower, source.upper), (10, 20))
        self.assertEqual(Window.constructions, [(30, 40)])

    def test_nested_and_interleaved_edits_rebuild_each_parent_once(self):
        left, right, kept = Window(1, 11), Window(2, 12), Window(3, 13)
        source = Record(left, right, kept, "original")
        Window.constructions.clear()
        Record.constructions.clear()
        callbacks, final = [], []

        def record_change(label):
            def apply(value):
                callbacks.append((label, value))
                self.assertEqual(Window.constructions, [])
                self.assertEqual(Record.constructions, [])
                return value + 10

            return apply

        def validate(candidate):
            final.append((candidate.left.lower, candidate.right.lower, candidate.tag))
            return Valid(candidate)

        batch = patch(
            edit_with(LEFT >> LOWER, record_change("left.lower")),
            edit_with(RIGHT >> LOWER, record_change("right.lower")),
            edit_with(LEFT >> UPPER, record_change("left.upper")),
            edit_with(RIGHT >> UPPER, record_change("right.upper")),
            edit(TAG, "updated"),
            validate=validate,
        )
        self.assertIs(batch.compile(), batch)
        self.assertIsInstance(batch(source), Valid)
        self.assertEqual(
            callbacks,
            [
                ("left.lower", 1),
                ("right.lower", 2),
                ("left.upper", 11),
                ("right.upper", 12),
            ],
        )
        self.assertEqual(Window.constructions, [(11, 21), (12, 22)])
        self.assertEqual(Record.constructions, [(11, 12, "updated")])
        self.assertEqual(final, [(11, 12, "updated")])
        callbacks.clear()
        Window.constructions.clear()
        Record.constructions.clear()
        changed = batch(source).value
        self.assertIs(changed.kept, kept)
        self.assertIs(source.left, left)
        self.assertIs(source.right, right)
        self.assertEqual(source.tag, "original")

    def test_dictionary_and_list_grouping_preserve_order_shape_and_sharing(self):
        source = {"values": [1, 2, 3], "kept": [4, 5], "alias": [1, 2, 3]}
        source["alias"] = source["values"]
        values = item("values", list)
        batch = patch(
            edit(values >> at_index(0, int), 10),
            edit_with(values >> at_index(2, int), lambda value: value * 10),
            edit(item("kept", list) >> at_index(1, int), 50),
        )
        changed = batch(source).value
        self.assertEqual(list(changed), ["values", "kept", "alias"])
        self.assertEqual(
            changed, {"values": [10, 2, 30], "kept": [4, 50], "alias": [1, 2, 3]}
        )
        self.assertIs(changed["alias"], source["values"])
        self.assertEqual(source["kept"], [4, 5])
        self.assertEqual(source["values"], [1, 2, 3])

    def test_rejects_duplicate_overlapping_and_opaque_plans_before_execution(self):
        calls = []
        values = item("values", list)

        def never(_):
            calls.append("called")

        whole = edit_with(values, never)
        descendant = edit(values >> at_index(0, int), 1)
        for edits in ((whole, whole), (whole, descendant), (descendant, whole)):
            with (
                self.subTest(edits=edits),
                self.assertRaisesRegex(ValueError, "overlapping"),
            ):
                patch(*edits)
        with self.assertRaisesRegex(ValueError, "overlapping"):
            patch(edit(item(1, int), 1), edit(item(True, int), 2))
        with self.assertRaisesRegex(TypeError, "patch edits require"):
            edit(lens(never, never, name="opaque"), 1)
        self.assertEqual(calls, [])

    def test_overlap_detection_matches_native_dictionary_keys(self):
        key = float("nan")
        with self.assertRaisesRegex(ValueError, "overlapping"):
            patch(edit(item(key, int), 2), edit(item(key, int), 3))

        distinct = float("nan")
        source = {key: 1, distinct: 4}
        outcome = patch(edit(item(key, int), 2), edit(item(distinct, int), 3))(source)
        self.assertEqual(outcome, Valid({key: 2, distinct: 3}))
        self.assertEqual(source, {key: 1, distinct: 4})

    def test_resolves_all_addresses_before_edit_callbacks_or_final_validation(self):
        calls = []
        source = {"present": [1], "empty": []}
        batch = patch(
            edit_with(
                item("present", list) >> at_index(0, int),
                lambda value: calls.append(value),
            ),
            edit(item("empty", list) >> at_index(2, int), 2),
            validate=lambda candidate: calls.append(candidate),
        )
        self.assertEqual(
            batch(source),
            Invalid(
                (MissingStructure((Segment("key", "empty"), Segment("index", 2))),)
            ),
        )
        self.assertEqual(calls, [])
        self.assertEqual(source, {"present": [1], "empty": []})

    def test_rebuilder_errors_accumulate_in_independent_parents(self):
        source = Record(Window(1, 11), Window(2, 12), Window(3, 13), "original")
        Window.constructions.clear()
        Record.constructions.clear()
        final_calls = []
        invalid = patch(
            edit(LEFT >> LOWER, 5),
            edit(RIGHT >> UPPER, 9),
            validate=lambda candidate: final_calls.append(candidate),
        )
        self.assertEqual(
            invalid(source),
            Invalid(
                (
                    ValidationFailure(
                        "width must be ten", (Segment("field", "left"),), "width"
                    ),
                    ValidationFailure(
                        "width must be ten", (Segment("field", "right"),), "width"
                    ),
                )
            ),
        )
        self.assertEqual(Window.constructions, [(5, 11), (2, 9)])
        self.assertEqual(Record.constructions, [])
        self.assertEqual(final_calls, [])
        self.assertEqual((source.left.lower, source.right.upper), (1, 12))

    def test_callback_rejection_is_located_and_skips_later_callbacks_and_rebuild(self):
        source = Window(1, 11)
        Window.constructions.clear()
        calls = []

        def reject(value):
            calls.append(value)
            raise ValidationRejected(ValidationFailure("denied", code="permission"))

        batch = patch(
            edit_with(LOWER, reject),
            edit_with(UPPER, lambda value: calls.append(value)),
        )
        self.assertEqual(
            batch(source),
            Invalid(
                (
                    ValidationFailure(
                        "denied", (Segment("field", "lower"),), "permission"
                    ),
                )
            ),
        )
        self.assertEqual(calls, [1])
        self.assertEqual(Window.constructions, [])

    def test_final_validator_can_reject_or_return_a_normalized_candidate(self):
        source = {"a": 1, "b": 2}
        a, b = item("a", int), item("b", int)
        calls = []

        def validate(candidate):
            calls.append(dict(candidate))
            if candidate["a"] > candidate["b"]:
                return Invalid(
                    (ValidationFailure("a exceeds b", (Segment("key", "a"),)),)
                )
            return Valid({**candidate, "sum": candidate["a"] + candidate["b"]})

        failed = patch(edit(a, 4), edit(b, 3), validate=validate)(source)
        self.assertEqual(
            failed, Invalid((ValidationFailure("a exceeds b", (Segment("key", "a"),)),))
        )
        self.assertEqual(
            patch(edit(a, 3), edit(b, 4), validate=validate)(source),
            Valid({"a": 3, "b": 4, "sum": 7}),
        )
        self.assertEqual(calls, [{"a": 4, "b": 3}, {"a": 3, "b": 4}])
        self.assertEqual(source, {"a": 1, "b": 2})

    def test_unexpected_exception_propagates_with_original_identity(self):
        error = ValueError("unexpected")

        def bug(_):
            raise error

        source = {"n": 1}
        n = item("n", int)
        for operation in (patch(edit_with(n, bug)), patch(edit(n, 2), validate=bug)):
            with self.assertRaises(ValueError) as raised:
                operation(source)
            self.assertIs(raised.exception, error)
            self.assertEqual(source, {"n": 1})
        with self.assertRaises(TypeError):
            patch(edit(n, 2), validate=lambda _: None)(source)

    def test_declared_field_missing_is_located_and_legacy_read_raises(self):
        source = object.__new__(Window)
        missing = MissingStructure((Segment("field", "lower"),))
        self.assertEqual(LOWER.modify_result(Ok)(source), Err(missing))
        self.assertEqual(patch(edit(LOWER, 1))(source), Invalid((missing,)))
        with self.assertRaises(AttributeError):
            LOWER.view(source)

    def test_patch_repr_does_not_touch_source_or_payload(self):
        class Payload:
            def __repr__(self):
                raise AssertionError("called payload repr")

        def no_callback(_):
            raise AssertionError("called callback")

        replacement = edit(item("payload", Payload), Payload())
        operation = patch(replacement, validate=no_callback)
        self.assertIn("set=<", repr(replacement))
        self.assertIn("Patch(", repr(operation))
        self.assertEqual(repr(at_index(0, int)), "Lens(at_index(0))")
        with self.assertRaises(ValueError):
            at_index(-1, int)
        with self.assertRaises(TypeError):
            at_index(True, int)
