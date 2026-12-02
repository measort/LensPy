from __future__ import annotations

import unittest

from plan import EACH, Field, Operation, SharedPlan, apply_sequential


PATH = (Field("sections"), EACH, Field("blocks"), EACH, Field("text"))
META_PATH = (
    Field("sections"), EACH, Field("blocks"), EACH, Field("metadata"), Field("keep")
)


def document(section_count: int = 2, blocks_per_section: int = 3) -> dict:
    return {
        "title": "unchanged",
        "sections": [
            {
                "name": f"s{section}",
                "blocks": [
                    {"text": f"{section}:{block}", "metadata": {"keep": True}}
                    for block in range(blocks_per_section)
                ],
            }
            for section in range(section_count)
        ],
    }


def append_text(suffix: str, events: list[tuple[str, str]] | None = None):
    def transform(value: object) -> object:
        assert isinstance(value, str)
        if events is not None:
            events.append((suffix, value))
        return value + suffix
    return transform


class SharedPlanTests(unittest.TestCase):
    def test_matches_sequential_and_preserves_callback_order(self) -> None:
        source = document()
        sequential_events: list[tuple[str, str]] = []
        shared_events: list[tuple[str, str]] = []
        sequential_ops = tuple(
            Operation(PATH, append_text(suffix, sequential_events), suffix)
            for suffix in ("-N", "-T", "-R")
        )
        shared_ops = tuple(
            Operation(PATH, append_text(suffix, shared_events), suffix)
            for suffix in ("-N", "-T", "-R")
        )

        expected, sequential_stats = apply_sequential(source, sequential_ops)
        actual, shared_stats = SharedPlan(shared_ops).execute_with_stats(source)

        self.assertEqual(actual, expected)
        self.assertEqual(shared_events, sequential_events)
        self.assertEqual(source, document())
        self.assertEqual(shared_stats.list_visits * 3, sequential_stats.list_visits)
        self.assertEqual(shared_stats.dict_reads * 3, sequential_stats.dict_reads)
        self.assertLess(shared_stats.dict_rebuilds, sequential_stats.dict_rebuilds)
        self.assertLess(shared_stats.list_rebuilds, sequential_stats.list_rebuilds)

    def test_distinct_leaf_paths_share_each_prefix_and_parent_rebuild(self) -> None:
        source = document()
        operations = (
            Operation(PATH, append_text("!")),
            Operation(META_PATH, lambda value: not value, "toggle-metadata"),
        )
        expected, sequential_stats = apply_sequential(source, operations)
        actual, shared_stats = SharedPlan(operations).execute_with_stats(source)

        self.assertEqual(actual, expected)
        self.assertEqual(shared_stats.list_visits, 8)
        self.assertEqual(sequential_stats.list_visits, 16)
        self.assertLess(shared_stats.dict_rebuilds, sequential_stats.dict_rebuilds)
        self.assertEqual(actual["sections"][0]["blocks"][0]["metadata"]["keep"], False)
        self.assertEqual(source["sections"][0]["blocks"][0]["metadata"]["keep"], True)

    def test_unmodified_branches_retain_identity(self) -> None:
        source = document()
        untouched = source["sections"][0]["blocks"][1]["metadata"]
        plan = SharedPlan((Operation(PATH, append_text("!")),))
        result = plan.execute(source)

        self.assertIs(result["sections"][0]["blocks"][1]["metadata"], untouched)
        self.assertEqual(source["sections"][0]["blocks"][1]["text"], "0:1")
        self.assertIsNot(result, source)

    def test_noop_preserves_entire_source_identity(self) -> None:
        source = document()
        plan = SharedPlan((Operation(PATH, lambda value: value),))
        result, stats = plan.execute_with_stats(source)
        self.assertIs(result, source)
        self.assertEqual(stats.dict_rebuilds, 0)
        self.assertEqual(stats.list_rebuilds, 0)

    def test_empty_each_preserves_source_identity(self) -> None:
        source = {"sections": []}
        plan = SharedPlan((Operation(PATH, append_text("!")),))
        result = plan.execute(source)
        self.assertIs(result, source)

    def test_duplicate_path_is_a_sequential_focus_pipeline(self) -> None:
        source = document(1, 1)
        plan = SharedPlan((
            Operation(PATH, append_text("-a")),
            Operation(PATH, append_text("-b")),
        ))
        result = plan.execute(source)
        self.assertEqual(result["sections"][0]["blocks"][0]["text"], "0:0-a-b")

    def test_pure_fusion_requires_explicit_pure_total_contract(self) -> None:
        with self.assertRaises(ValueError):
            SharedPlan((Operation(PATH, append_text("!")),), strategy="pure_fusion")

    def test_pure_fusion_matches_sequential_for_independent_pure_paths(self) -> None:
        operations = (
            Operation(PATH, lambda value: value + "!", assume_pure_total=True),
            Operation(META_PATH, lambda value: not value, assume_pure_total=True),
        )
        source = document()
        expected, _ = apply_sequential(source, operations)
        actual, _ = SharedPlan(operations, strategy="pure_fusion").execute_with_stats(source)
        self.assertEqual(actual, expected)
        self.assertEqual(source, document())

    def test_prefix_overlap_is_rejected(self) -> None:
        parent = (Field("sections"), EACH, Field("blocks"))
        with self.assertRaises(ValueError):
            SharedPlan((
                Operation(parent, lambda value: value),
                Operation((*parent, EACH, Field("text")), lambda value: value),
            ))
        with self.assertRaises(ValueError):
            SharedPlan((
                Operation((*parent, EACH, Field("text")), lambda value: value),
                Operation(parent, lambda value: value),
            ))

    def test_missing_field_preflight_happens_before_any_callback(self) -> None:
        source = document(1, 2)
        del source["sections"][0]["blocks"][1]["text"]
        events: list[object] = []
        plan = SharedPlan((Operation(PATH, lambda value: events.append(value) or value),))

        with self.assertRaises(KeyError):
            plan.execute(source)
        self.assertEqual(events, [])

    def test_missing_field_and_wrong_container_are_explicit(self) -> None:
        plan = SharedPlan((Operation(PATH, append_text("!")),))
        with self.assertRaises(KeyError):
            plan.execute({"sections": [{"blocks": [{"wrong": "x"}]}]})
        with self.assertRaises(TypeError):
            plan.execute({"sections": {"blocks": []}})

    def test_callback_exception_stops_later_callbacks_and_preserves_source(self) -> None:
        events: list[str] = []

        def fail(value: object) -> object:
            events.append(str(value))
            if value == "0:1":
                raise LookupError("stop")
            return value

        source = document()
        plan = SharedPlan((Operation(PATH, fail),))
        with self.assertRaisesRegex(LookupError, "stop"):
            plan.execute(source)
        self.assertEqual(events, ["0:0", "0:1"])
        self.assertEqual(source, document())


if __name__ == "__main__":
    unittest.main()
