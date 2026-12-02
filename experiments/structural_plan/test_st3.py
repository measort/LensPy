"""Compare callback-independent programs with real fast LensPy Updates."""

import sys
import unittest
from itertools import product
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lenspy import Update, at_index, each_list, item
from st3 import prepare_family


def ordinary(optics, callbacks):
    updates = iter(
        optic.modify(callback, backend="fast")
        for optic, callback in zip(optics, callbacks, strict=True)
    )
    combined = next(updates)
    for update in updates:
        combined = combined.then(update)
    return combined


ROWS = item("groups", list) >> each_list(dict) >> item("rows", list) >> each_list(dict)
LEFT = ROWS >> item("left", object)
RIGHT = ROWS >> item("right", object)


class PreparedFamilyTests(unittest.TestCase):
    def compare(self, optics, scenario):
        """Give each runner its own input, callback state and exception objects."""
        expected = scenario(lambda callbacks: ordinary(optics, callbacks))
        for specialize in (False, True):
            with self.subTest(specialize=specialize):
                family = prepare_family(optics, specialize=specialize)
                self.assertEqual(scenario(family.bind), expected)
        return expected

    def test_interleaved_profiles_are_reusable_real_updates(self):
        optics = (LEFT, RIGHT, LEFT)

        def scenario(bind):
            events = []

            def mark(label):
                def edit(value):
                    events.append((label, value))
                    return value + label

                return edit

            source = {
                "groups": [
                    {"rows": [{"left": "a", "right": "b"}]},
                    {"rows": []},
                    {"rows": [{"left": "c", "right": "d"}]},
                ]
            }
            callbacks = tuple(map(mark, "123"))
            one = bind(callbacks)
            two = bind(tuple(map(mark, "XYZ")))
            self.assertIsInstance(one, Update)
            self.assertEqual(one.backend, "fast")
            self.assertIs(one.compile(), one)
            self.assertEqual(repr(one), repr(ordinary(optics, callbacks)))
            self.assertEqual(events, [])
            outputs = [update(source) for update in (one, two, one)]
            self.assertEqual(outputs[0], outputs[2])
            self.assertNotEqual(outputs[0], outputs[1])
            then = one.then(lambda result: result["groups"][0]["rows"][0]["left"])
            self.assertEqual(then(source), "a13")
            return outputs, events

        _, trace = self.compare(optics, scenario)
        self.assertEqual(
            trace[:6],
            [("1", "a"), ("1", "c"), ("2", "b"), ("2", "d"), ("3", "a1"), ("3", "c1")],
        )

    def test_identity_and_aliases_follow_each_list_and_item_rebuilds(self):
        def scenario(bind):
            marker = object()
            row = {"left": marker, "meta": object()}
            empty = []
            group = {"rows": [row, row]}
            source = {"groups": [{"rows": empty}, group, group], "meta": object()}
            calls = []

            def keep(focus):
                self.assertIs(focus, marker)
                calls.append(focus)
                return focus

            result = bind((keep,))(source)
            groups = result["groups"]
            first, second = groups[1:]
            self.assertEqual(len(calls), 4)
            return (
                result is source,
                groups is source["groups"],
                groups[0] is source["groups"][0],
                groups[0]["rows"] is empty,
                first is second,
                first is group,
                first["rows"] is group["rows"],
                first["rows"] is second["rows"],
                first["rows"][0] is row,
                first["rows"][0] is first["rows"][1],
                first["rows"][0]["meta"] is row["meta"],
                result["meta"] is source["meta"],
            )

        self.assertEqual(
            self.compare((LEFT,), scenario),
            (
                False,
                False,
                False,
                True,
                False,
                False,
                False,
                False,
                False,
                False,
                True,
                True,
            ),
        )

    def test_later_structure_errors_preserve_callback_prefix(self):
        class RowSubclass(dict):
            pass

        class RowsSubclass(list):
            pass

        def scenario(bind):
            def run(groups):
                events = []
                program = bind(
                    (
                        lambda x: events.append(("L", x)) or x,
                        lambda x: events.append(("R", x)) or x,
                    )
                )
                with self.assertRaises((KeyError, TypeError)) as raised:
                    program({"groups": groups})
                return type(raised.exception), raised.exception.args, events

            valid = {"rows": [{"left": 1, "right": 2}]}
            return [
                run([valid, {"rows": [{"left": 3}]}]),
                run([valid, {"rows": [RowSubclass(left=3, right=4)]}]),
                run([valid, {"rows": RowsSubclass()}]),
            ]

        missing, bad_row, bad_list = self.compare((LEFT, RIGHT), scenario)
        self.assertEqual(
            missing, (KeyError, ("right",), [("L", 1), ("L", 3), ("R", 2)])
        )
        self.assertEqual(bad_row[2], [("L", 1)])
        self.assertEqual(bad_list[2], [("L", 1)])

    def test_callback_error_wins_over_later_lookup_then_reuses_program(self):
        def scenario(bind):
            events = []
            failure = RuntimeError("callback")

            def fail_on_zero(value):
                events.append(value)
                if value == 0:
                    raise failure
                return value + 1

            program = bind((fail_on_zero, fail_on_zero))
            with self.assertRaises(RuntimeError) as raised:
                program({"groups": [{"rows": [{"left": 0}, {}]}]})
            self.assertIs(raised.exception, failure)
            result = program({"groups": [{"rows": [{"left": 1, "right": 2}]}]})
            return events, result

        events, _ = self.compare((LEFT, RIGHT), scenario)
        self.assertEqual(events, [0, 1, 2])

    def test_callback_can_mutate_source_between_lookup_and_copy(self):
        def scenario(bind):
            row = {"left": 1, "right": 2}
            rows = [row]
            source = {"groups": [{"rows": rows}]}
            events = []

            def edit(value):
                events.append(("L", value))
                if value == 1:
                    row["right"] = 30
                    rows.append({"left": 4, "right": 5})
                    source["metadata"] = "added"
                return value * 10

            def read(value):
                events.append(("R", value))
                return value

            result = bind((edit, read))(source)
            return result, source, events

        result, source, events = self.compare((LEFT, RIGHT), scenario)
        self.assertEqual(events, [("L", 1), ("L", 4), ("R", 30), ("R", 5)])
        self.assertEqual(result["metadata"], "added")
        self.assertEqual(source["groups"][0]["rows"][0]["left"], 1)

    def test_overlapping_paths_read_the_previous_update_output(self):
        key = "quotes'\" and newline\n\N{SNOWMAN}"
        parent = item(key, list)
        leaf = parent >> each_list(list) >> each_list(str, int)

        def scenario(bind):
            source = {key: [["old"]]}
            result = bind((lambda _: [[], ["2", "3"]], int))(source)
            return result, source

        result, original = self.compare((parent, leaf), scenario)
        self.assertEqual(result, {key: [[], [2, 3]]})
        self.assertEqual(original, {key: [["old"]]})

    def test_all_field_and_list_step_patterns_through_depth_four(self):
        # Cover every boundary of a straight-line item block, including
        # leading/trailing and consecutive traversals with empty branches.
        for length in range(1, 5):
            for traversals in product((False, True), repeat=length):
                steps = [
                    each_list(object) if each else item(str(index), object)
                    for index, each in enumerate(traversals)
                ]
                optic = steps[0]
                for step in steps[1:]:
                    optic = optic >> step

                def fixture(index, seed):
                    if index == length:
                        return seed
                    if traversals[index]:
                        if seed == 2:
                            return []
                        return [
                            fixture(index + 1, 2 * seed + offset) for offset in (1, 2)
                        ]
                    return {str(index): fixture(index + 1, seed), "unchanged": seed}

                def scenario(bind):
                    source = fixture(0, 0)
                    seen = []

                    def replace(value):
                        seen.append(value)
                        return ("new", value)

                    return bind((replace,))(source), source, seen

                with self.subTest(traversals=traversals):
                    self.compare((optic,), scenario)

    def test_callback_reenters_same_and_independently_bound_updates(self):
        def scenario(bind):
            events = []

            def outer(value):
                events.append(("outer", value))
                if value == 0:
                    events.append(("inner-results", one([2]), two([3])))
                return value + 10

            def inner(value):
                events.append(("inner", value))
                return value * 2

            one = bind((outer,))
            two = bind((inner,))
            return one([1, 0, 4]), events

        result, events = self.compare((each_list(int),), scenario)
        self.assertEqual(result, [11, 10, 14])
        self.assertEqual(
            events,
            [
                ("outer", 1),
                ("outer", 0),
                ("outer", 2),
                ("inner", 3),
                ("inner-results", [12], [6]),
                ("outer", 4),
            ],
        )

    def test_family_rejects_unsupported_primitives_and_wrong_binding_arity(self):
        for specialize in (False, True):
            for optics in ((), (item(3, int),), (at_index(0, str),)):
                with (
                    self.subTest(specialize=specialize, optics=optics),
                    self.assertRaises(ValueError),
                ):
                    prepare_family(optics, specialize=specialize)
            family = prepare_family((LEFT,), specialize=specialize)
            for callbacks in ((), (str, str)):
                with (
                    self.subTest(specialize=specialize, callbacks=callbacks),
                    self.assertRaises(ValueError),
                ):
                    family.bind(callbacks)


if __name__ == "__main__":
    unittest.main()
