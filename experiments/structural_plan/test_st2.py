"""Contracts for the prepared structural program, including its narrower grammar."""

import unittest
from copy import deepcopy

from plan import EACH, Field, Operation, SharedPlan, apply_sequential
from st2 import compile_program


PREFIX = (Field("groups"), EACH, Field("rows"), EACH)
LEFT = (*PREFIX, Field("left"))
RIGHT = (*PREFIX, Field("right"))
STRATEGIES = ("stage", "pure_fusion")


def identity(value):
    return value


class CompiledProgramTests(unittest.TestCase):
    def test_ragged_and_aliased_occurrences_match_sequential_values(self):
        row = {"left": 2, "right": 8}
        operations = (
            Operation(RIGHT, lambda n: n - 3, assume_pure_total=True),
            Operation(LEFT, lambda n: n * 2, assume_pure_total=True),
            Operation(RIGHT, lambda n: n * n, assume_pure_total=True),
        )
        sources = (
            {"groups": []},
            {"groups": [{"rows": []}]},
            {"groups": [{"rows": []}, {"rows": [row, row]}, {"rows": [row]}]},
        )
        for strategy in STRATEGIES:
            program = compile_program(operations, strategy=strategy)
            for source in sources:
                with self.subTest(strategy=strategy, source=source):
                    before = deepcopy(source)
                    expected, _ = apply_sequential(source, operations)
                    actual = program(source)
                    self.assertEqual(actual, expected)
                    self.assertEqual(source, before)
                    if source is sources[-1]:
                        self.assertIs(actual["groups"][0], source["groups"][0])
                    else:
                        self.assertIs(actual, source)

    def test_stage_effects_follow_declaration_then_depth_first_order(self):
        events = []

        def record(label):
            def transform(value):
                events.append((label, value))
                return value + label

            return transform

        row = {"left": "a", "right": "b"}
        other = {"left": "c", "right": "d"}
        source = {"groups": [{"rows": [row, row]}, {"rows": []}, {"rows": [other]}]}
        operations = (
            Operation(LEFT, record("1")),
            Operation(RIGHT, record("2")),
            Operation(LEFT, record("3")),
        )
        actual = compile_program(operations)(source)
        self.assertEqual(
            events,
            [
                ("1", "a"),
                ("1", "a"),
                ("1", "c"),
                ("2", "b"),
                ("2", "b"),
                ("2", "d"),
                ("3", "a1"),
                ("3", "a1"),
                ("3", "c1"),
            ],
        )
        self.assertEqual(actual["groups"][2]["rows"], [{"left": "c13", "right": "d2"}])

    def test_stage_preflights_later_siblings_before_first_callback(self):
        events = []
        operations = (Operation(LEFT, events.append), Operation(RIGHT, events.append))
        source = {
            "groups": [{"rows": [{"left": 1, "right": 2}]}, {"rows": [{"left": 3}]}]
        }
        with self.assertRaises(KeyError) as error:
            compile_program(operations)(source)
        self.assertEqual(error.exception.args, ("right",))
        self.assertEqual(events, [])

    def test_stage_exception_propagates_and_same_program_can_run_again(self):
        events = []
        failure = RuntimeError("stop at second row")

        def transform(n):
            events.append(n)
            if n == 2:
                raise failure
            return n + 100

        program = compile_program(
            (Operation(LEFT, transform), Operation(RIGHT, transform))
        )
        bad = {"groups": [{"rows": [{"left": 1, "right": 9}, {"left": 2, "right": 8}]}]}
        before = deepcopy(bad)
        with self.assertRaises(RuntimeError) as error:
            program(bad)
        self.assertIs(error.exception, failure)
        self.assertEqual(events, [1, 2])
        self.assertEqual(bad, before)
        good = {"groups": [{"rows": [{"left": 5, "right": 7}]}]}
        self.assertEqual(
            program(good)["groups"][0]["rows"], [{"left": 105, "right": 107}]
        )
        self.assertEqual(events, [1, 2, 5, 7])

    def test_stage_callback_can_reenter_the_same_program(self):
        def transform(n):
            if n == 0:
                self.assertEqual(program([{"n": 2}]), [{"n": 12}])
            return n + 10

        program = compile_program((Operation((EACH, Field("n")), transform),))
        self.assertEqual(program([{"n": 1}, {"n": 0}]), [{"n": 11}, {"n": 10}])

    def test_copy_on_write_uses_final_identity_and_preserves_other_branches(self):
        original = [1]
        untouched = {"left": []}
        changed = {"left": original, "sibling": []}
        source = {"groups": [{"rows": [untouched, changed, untouched]}]}
        copy_nonempty = Operation(
            LEFT, lambda v: v.copy() if v else v, assume_pure_total=True
        )
        restore = Operation(
            LEFT, lambda v: original if v else v, assume_pure_total=True
        )
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                result = compile_program((copy_nonempty,), strategy=strategy)(source)
                rows = result["groups"][0]["rows"]
                self.assertEqual(result, source)
                self.assertIsNot(result, source)
                self.assertIsNot(rows[1]["left"], original)
                self.assertIs(rows[1]["sibling"], changed["sibling"])
                self.assertIs(rows[0], untouched)
                self.assertIs(rows[2], untouched)
                pipeline = compile_program((copy_nonempty, restore), strategy=strategy)
                self.assertIs(pipeline(source), source)

    def test_exact_containers_and_missing_prefix_field_match_st1_errors(self):
        class DictSubclass(dict):
            pass

        class ListSubclass(list):
            pass

        operations = (Operation(LEFT, identity, assume_pure_total=True),)
        invalid = (
            DictSubclass(groups=[]),
            {"groups": ListSubclass()},
            {"groups": [()]},
            {"groups": [{}]},
            {"groups": [{"rows": ()}]},
            {"groups": [{"rows": [DictSubclass(left=1)]}]},
            {"groups": [{"rows": [{}]}]},
        )
        for strategy in STRATEGIES:
            reference = SharedPlan(operations, strategy=strategy)
            program = compile_program(operations, strategy=strategy)
            for source in invalid:
                with self.subTest(strategy=strategy, source=source):
                    with self.assertRaises((KeyError, TypeError)) as expected:
                        reference.execute(source)
                    with self.assertRaises(type(expected.exception)) as actual:
                        program(source)
                    if isinstance(expected.exception, KeyError):
                        self.assertEqual(actual.exception.args, expected.exception.args)

    def test_pure_fusion_requires_a_true_declaration_on_every_operation(self):
        first = Operation(LEFT, identity, assume_pure_total=True)
        for undeclared in (
            Operation(RIGHT, identity),
            Operation(LEFT, identity, assume_pure_total=1),
        ):
            with self.subTest(undeclared=undeclared), self.assertRaises(ValueError):
                compile_program((first, undeclared), strategy="pure_fusion")

    def test_unsupported_path_sets_are_rejected_at_preparation(self):
        other_prefix = (Field("other"), EACH, Field("left"))
        for paths in (
            (),
            ((),),
            (PREFIX,),
            (LEFT, PREFIX),
            (PREFIX, LEFT),
            (LEFT, other_prefix),
            ((Field(7), Field("leaf")),),
            ((Field("leaf"), EACH),),
        ):
            with self.subTest(paths=paths), self.assertRaises(ValueError):
                compile_program(tuple(Operation(path, identity) for path in paths))
        with self.assertRaises(ValueError):
            compile_program((Operation(LEFT, identity),), strategy="other")

    def test_literal_keys_and_adjacent_field_or_each_steps(self):
        key = "quotes'\" and newline\n\N{SNOWMAN}"
        operation = Operation((Field(key),), str.upper, assume_pure_total=True)
        nested = Operation(
            (Field(key), Field(""), EACH, EACH, Field(key)),
            str.upper,
            assume_pure_total=True,
        )
        for strategy in STRATEGIES:
            with self.subTest(strategy=strategy):
                self.assertEqual(
                    compile_program((operation,), strategy=strategy)({key: "a"}),
                    {key: "A"},
                )
                source = {key: {"": [[], [{key: "b"}, {key: "c"}]]}}
                self.assertEqual(
                    compile_program((nested,), strategy=strategy)(source),
                    {key: {"": [[], [{key: "B"}, {key: "C"}]]}},
                )


if __name__ == "__main__":
    unittest.main()
