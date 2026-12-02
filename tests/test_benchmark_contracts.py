"""Guard the claimed scope of the microbenchmark's two handwritten baselines."""

import asyncio
import copy
import importlib.util
import unittest
from dataclasses import dataclass, replace
from pathlib import Path
from unittest.mock import patch as mock_patch

import lenspy as lp


spec = importlib.util.spec_from_file_location(
    "lenspy_effect_benchmark",
    Path(__file__).resolve().parents[1] / "benchmarks" / "effect_interpretation.py",
)
benchmark = importlib.util.module_from_spec(spec)
spec.loader.exec_module(benchmark)


@dataclass(frozen=True, slots=True)
class AnnotatedFailure(lp.ValidationFailure):
    severity: int = 7


class BenchmarkContractTests(unittest.IsolatedAsyncioTestCase):
    async def test_every_lane_agrees_on_the_declared_input_family(self):
        for name, (source, factories, asynchronous) in benchmark.make_cases(lp, 4).items():
            original = copy.deepcopy(source)
            expected = None
            for implementation, factory in factories.items():
                with self.subTest(case=name, implementation=implementation):
                    run = factory()
                    result = await run(source) if asynchronous else run(source)
                    if expected is None:
                        expected = result
                    self.assertEqual(result, expected)
                    self.assertEqual(source, original)
                    if type(source) is list and not source:
                        value = result if type(result) is list else result.value
                        self.assertIs(value, source)

    async def test_checked_callbacks_preserve_visits_and_issue_subclasses(self):
        failure = AnnotatedFailure("bad", (lp.Segment("validation", "rule"),))
        source = [1, -1, 2, -2]
        visited = []

        def result(value):
            visited.append(value)
            return lp.Err(failure) if value < 0 else lp.Ok(value + 1)

        def validated(value):
            visited.append(value)
            return lp.Invalid((failure,)) if value < 0 else lp.Valid(value + 1)

        cases = benchmark.make_cases(lp, 4, callbacks={"result": result, "validated": validated})
        for effect, expected_visits in (("result", [1, -1]), ("validated", source)):
            for prefix in ("sync", "async/no_sleep"):
                _, factories, asynchronous = cases[f"{prefix}/{effect}_list"]
                expected = None
                for implementation in ("handwritten_callback", "lenspy"):
                    with self.subTest(effect=effect, prefix=prefix, implementation=implementation):
                        visited.clear()
                        run = factories[implementation]()
                        outcome = await run(source) if asynchronous else run(source)
                        self.assertEqual(visited, expected_visits)
                        if expected is None:
                            expected = outcome
                        self.assertEqual(outcome, expected)
                        issues = (outcome.error,) if effect == "result" else outcome.errors
                        self.assertTrue(all(type(issue) is AnnotatedFailure for issue in issues))
                        self.assertEqual(issues[0].path, (lp.Segment("index", 1),) + failure.path)
                        self.assertEqual(issues[0].severity, 7)

    async def test_explicit_checked_rejection_shortcircuits_or_accumulates(self):
        failures = (lp.ValidationFailure("one"), lp.ValidationFailure("two"))
        source = [1, -1, 2, -2]
        visited = []

        def result(value):
            visited.append(value)
            if value < 0:
                raise lp.ValidationRejected(*failures)
            return lp.Ok(value + 1)

        def validated(value):
            outcome = result(value)
            return lp.Valid(outcome.value)

        cases = benchmark.make_cases(lp, 4, callbacks={"result": result, "validated": validated})
        for effect, expected_visits, expected_issues in (
            ("result", [1, -1], 1), ("validated", source, 4),
        ):
            for prefix in ("sync", "async/no_sleep"):
                _, factories, asynchronous = cases[f"{prefix}/{effect}_list"]
                outcomes = []
                for implementation in ("handwritten_callback", "lenspy"):
                    visited.clear()
                    run = factories[implementation]()
                    outcome = await run(source) if asynchronous else run(source)
                    self.assertEqual(visited, expected_visits)
                    self.assertEqual(len((outcome.error,) if effect == "result" else outcome.errors), expected_issues)
                    outcomes.append(outcome)
                self.assertEqual(*outcomes)

    async def test_patch_reads_before_callbacks_and_keeps_rejection_group(self):
        reads, calls = [], []

        class Key:
            def __init__(self, number):
                self.number = number

            def __hash__(self):
                reads.append(self.number)
                return self.number

        keys = tuple(Key(index) for index in range(3))
        source = dict(zip(keys, (1, 2, 3), strict=True))
        failures = (AnnotatedFailure("bad"), lp.ValidationFailure("another"))

        def change(value):
            # A missing later address must never allow an earlier callback.
            self.assertEqual(reads[:3], [0, 1, 2])
            calls.append(value)
            if value == 2:
                raise lp.ValidationRejected(*failures)
            return value + 1

        async def change_async(value):
            return change(value)

        expected = lp.Invalid(tuple(
            replace(issue, path=(lp.Segment("key", keys[1]),)) for issue in failures
        ))
        for asynchronous in (False, True):
            callback = change_async if asynchronous else change
            edit = lp.edit_with_async if asynchronous else lp.edit_with
            prepare = lp.patch_async if asynchronous else lp.patch
            operations = (
                benchmark.handwritten_patch(lp, keys, ((asynchronous, callback) for _ in keys), asynchronous=asynchronous),
                prepare(*(edit(lp.item(key, int), callback) for key in keys)),
            )
            self.assertEqual(calls, [])
            for run in operations:
                reads.clear()
                calls.clear()
                outcome = await run(source) if asynchronous else run(source)
                self.assertEqual(outcome, expected)
                self.assertEqual(calls, [1, 2])
                self.assertEqual(list(source.values()), [1, 2, 3])
            calls.clear()

    async def test_patch_missing_address_and_unexpected_exception_contract(self):
        keys = ("a", "b", "c")
        visited = []
        error = ValueError("unexpected")

        def change(value):
            visited.append(value)
            if value == 2:
                raise error
            return value + 1

        async def change_async(value):
            return change(value)

        for asynchronous in (False, True):
            callback = change_async if asynchronous else change
            edit = lp.edit_with_async if asynchronous else lp.edit_with
            prepare = lp.patch_async if asynchronous else lp.patch
            for run in (
                benchmark.handwritten_patch(lp, keys, ((asynchronous, callback) for _ in keys), asynchronous=asynchronous),
                prepare(*(edit(lp.item(key, int), callback) for key in keys)),
            ):
                visited.clear()
                incomplete = {"a": 1, "b": 2}
                outcome = await run(incomplete) if asynchronous else run(incomplete)
                self.assertEqual(outcome, lp.Invalid((lp.MissingStructure((lp.Segment("key", "c"),)),)))
                self.assertEqual(visited, [])
                complete = {"a": 1, "b": 2, "c": 3}
                with self.assertRaises(ValueError) as raised:
                    if asynchronous:
                        await run(complete)
                    else:
                        run(complete)
                self.assertIs(raised.exception, error)
                self.assertEqual(visited, [1, 2])
                self.assertEqual(complete, {"a": 1, "b": 2, "c": 3})

        visited.clear()
        cancelled = asyncio.CancelledError()

        async def cancel(value):
            visited.append(value)
            raise cancelled

        for run in (
            benchmark.handwritten_patch(lp, keys, ((True, cancel) for _ in keys), asynchronous=True),
            lp.patch_async(*(lp.edit_with_async(lp.item(key, int), cancel) for key in keys)),
        ):
            visited.clear()
            source = {"a": 1, "b": 2, "c": 3}
            with self.assertRaises(asyncio.CancelledError) as raised:
                await run(source)
            self.assertIs(raised.exception, cancelled)
            self.assertEqual(visited, [1])
            self.assertEqual(source, {"a": 1, "b": 2, "c": 3})

    async def test_fused_async_lane_keeps_the_scheduling_work(self):
        cases = benchmark.make_cases(lp, 4)
        for suffix, suspensions in (
            ("list", 4), ("result_early", 2), ("validated_mixed", 4),
            ("patch_64_8", 8), ("patch_mixed_64_8", 4),
        ):
            source, factories, _ = cases[f"async/sleep0/{suffix}"]
            for implementation, factory in factories.items():
                with self.subTest(case=suffix, implementation=implementation):
                    run = factory()
                    with mock_patch("asyncio.sleep", new_callable=unittest.mock.AsyncMock) as sleep:
                        await run(source)
                    self.assertEqual(sleep.await_count, suspensions)


if __name__ == "__main__":
    unittest.main()
