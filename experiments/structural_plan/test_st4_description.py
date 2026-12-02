"""Differential limits, effects and publication tests for cache placement."""

import inspect
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier
from unittest.mock import patch

from st4_description import POLICIES, Description, LazyNode, _render_known_tree, build

from lenspy import custom_lens, item


class DescriptionPlacementTests(unittest.TestCase):
    def test_limits_and_repr_before_and_after_warming(self):
        for depth in (1, 8, 16, 32, 128):
            baseline = build("uncached", depth)._description
            for policy in POLICIES:
                owner = build(policy, depth)
                root = owner._description
                for _ in range(2):
                    for limit in (-5, 0, 1, 8, 15, 16, 17, 32, 1000, True):
                        with self.subTest(depth=depth, policy=policy, limit=limit):
                            self.assertEqual(root.render(limit), baseline.render(limit))
                    self.assertEqual(owner.render(), baseline.render())
                    self.assertEqual(repr(root), repr(baseline))

    def test_limit_subclass_preserves_comparison_effects_even_after_warm(self):
        class ActiveLimit(int):
            def __eq__(self, other):
                raise AssertionError("render must not compare the limit for equality")

            def __gt__(self, other):
                seen.append(other)
                return other < 2

        limit = ActiveLimit(16)
        seen = []
        reference = build("uncached", 8)._description.render(limit)
        expected_trace = seen.copy()
        self.assertTrue(expected_trace)
        for policy in POLICIES:
            owner = build(policy, 8)
            owner.render()
            seen.clear()
            self.assertEqual(owner._description.render(limit), reference)
            self.assertEqual(seen, expected_trace)

    def test_node_retains_public_signature_persistence_and_per_root_state(self):
        self.assertEqual(
            tuple(inspect.signature(LazyNode).parameters),
            tuple(inspect.signature(Description).parameters),
        )
        left = LazyNode("left")
        right = LazyNode("right")
        combined = left.then(right)
        self.assertIs(combined.left, left)
        self.assertIs(combined.right, right)
        self.assertEqual(combined.render(), "left >> right")
        self.assertIsNone(left._memo)
        branch = left.then(LazyNode("other"))
        self.assertEqual(branch.render(), "left >> other")
        self.assertEqual(left.render(), "left")
        self.assertEqual(combined.render(1), "left >> ...")

    def test_invalid_label_errors_remain_deferred_and_are_never_cached(self):
        root = LazyNode("ok").then(LazyNode(42))
        self.assertEqual(root.render(1), "ok >> ...")
        for _ in range(2):
            with self.assertRaisesRegex(
                TypeError, "description label must be a string"
            ):
                root.render()
            self.assertIsNone(root._memo)

    def test_hostile_string_labels_still_use_bounded_builtin_storage(self):
        class Hostile(str):
            def __str__(self):
                raise AssertionError

            def __len__(self):
                raise AssertionError

            def __getitem__(self, key):
                raise AssertionError

        label = Hostile("a" * 2000)
        expected = Description(label).render()
        self.assertEqual(expected, "a" * 117 + "...")
        root = LazyNode(label)
        self.assertEqual(root.render(), expected)
        self.assertIs(type(root.render()), str)

    def test_unknown_descendant_can_read_active_attributes_each_time(self):
        reads = []

        class Active(Description):
            def __getattribute__(self, name):
                if name == "label":
                    reads.append(None)
                    return str(len(reads))
                return super().__getattribute__(name)

        def compare(root):
            reads.clear()
            return [root.render() for _ in range(2)], len(reads)

        active = Active()
        actual = LazyNode("first").then(active).then(LazyNode("last"))
        expected = Description("first").then(active).then(Description("last"))
        self.assertEqual(compare(actual), compare(expected))
        self.assertNotEqual(*compare(actual)[0])

    def test_cold_racing_threads_publish_only_complete_equal_results(self):
        original = Description.render
        workers = 4
        for root, read, cache in (
            (node := build("node", 32)._description, node.render, lambda: node._memo),
            (
                optic := item("a", dict) >> item("b", int),
                optic._render_description,
                lambda: optic._rendered_description,
            ),
        ):
            description = root if isinstance(root, LazyNode) else root._description
            expected = original(description)
            self.assertIsNone(cache())
            barrier = Barrier(workers, timeout=10)
            calls = []

            def racing_render(instance, limit=16):
                result = original(instance, limit)
                calls.append(instance)
                barrier.wait()
                return result

            with patch.object(Description, "render", racing_render):
                with ThreadPoolExecutor(max_workers=workers) as pool:
                    futures = [pool.submit(read) for _ in range(workers)]
                    self.assertEqual(
                        [f.result() for f in futures], [expected] * workers
                    )
                self.assertEqual(read(), expected)
            self.assertEqual(len(calls), workers)
            self.assertEqual(cache(), expected)

    def test_effectful_recipe_prepares_once_per_modify_with_warm_display(self):
        events = []

        def recipe(p, body):
            events.append("prepare")
            return p.item("value", body)

        def increment(value):
            events.append(value)
            return value + 1

        optic = custom_lens(recipe, name="custom")
        repr(optic)
        self.assertEqual(events, [])
        updates = [optic.modify(increment) for _ in range(2)]
        self.assertEqual(events, ["prepare", "prepare"])
        for update in updates:
            self.assertEqual(update({"value": 3}), {"value": 4})
        self.assertEqual(events, ["prepare", "prepare", 3, 3])

    def test_explicit_custom_description_is_outside_optic_cache_contract(self):
        # Counterexample to generalizing the PR #10 candidate to dynamic display
        # providers. Normal custom_lens(name=...) has a plain Description.
        calls = []

        class Active(Description):
            def render(self, limit=16):
                calls.append(None)
                return f"read {len(calls)}"

        custom = Active()
        optic = replace(item("x", int), _description=custom)
        self.assertEqual([custom.render(), custom.render()], ["read 1", "read 2"])
        self.assertEqual(
            [optic._render_description(), optic._render_description()],
            ["read 3", "read 3"],
        )

    def test_lru_has_bounded_retention_and_eviction(self):
        _render_known_tree.cache_clear()
        self.addCleanup(_render_known_tree.cache_clear)
        owners = [build("lru", 2) for _ in range(129)]
        for owner in owners:
            owner.render()
        self.assertEqual(_render_known_tree.cache_info().currsize, 128)
        self.assertEqual(_render_known_tree.cache_info().misses, 129)
        owners[0].render()
        self.assertEqual(_render_known_tree.cache_info().misses, 130)
