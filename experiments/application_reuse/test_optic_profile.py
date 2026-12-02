"""Positive controls for the untimed application instrumentation."""

import unittest

from lenspy import item, optics
from optic_profile import OpticProfile


class ProfileContracts(unittest.TestCase):
    def test_separate_uses_bindings_and_retained_text(self):
        candidate = hasattr(optics._Writable, "_display_for_modify")
        with OpticProfile() as profiler:
            left, right = item("record", dict), item("n", int)
            root = left >> right
            with profiler.phase("bind"):
                root.modify(abs)
                update = root.modify(abs)
            with profiler.phase("use"):
                for _ in range(4):
                    self.assertEqual(
                        update({"record": {"n": -3}}), {"record": {"n": 3}}
                    )
            retained = profiler.snapshot({"root": root, "update": update})
            del root, left, right, update
            dropped = profiler.snapshot()

        leaves, joint = (
            profiler.report()["instances"][:2],
            profiler.report()["instances"][2],
        )
        self.assertEqual([leaf["modify_binds"] for leaf in leaves], [0, 0])
        self.assertEqual((joint["path_steps"], joint["tree_height"]), (2, 2))
        self.assertEqual(joint["binds_by_phase"], {"bind": 2})
        self.assertEqual(joint["repeat_binds"], 1)
        self.assertEqual(joint["direct_update_calls_by_phase"], {"use": 4})
        self.assertEqual(joint["cache_fills"], int(candidate))
        self.assertEqual(joint["binds_arriving_with_cached_display"], int(candidate))
        self.assertEqual(len(retained["live_optics"]), 3)
        self.assertEqual(retained["live_directly_bound_updates_by_optic"], {3: 1})
        self.assertEqual(retained["distinct_cached_text_bytes"] > 0, candidate)
        self.assertEqual(dropped["live_optics"], [])
        self.assertFalse(dropped["live_directly_bound_updates_by_optic"])

    def test_fresh_instances_do_not_turn_into_repeat_binds(self):
        with OpticProfile() as profiler:
            for _ in range(100):
                item("n", int).modify(abs)({"n": -3})
            self.assertEqual(profiler.snapshot()["live_optics"], [])
        records = profiler.report()["instances"]
        self.assertEqual(len(records), 100)
        for row in records:
            self.assertEqual((row["modify_binds"], row["repeat_binds"]), (1, 0))
            self.assertEqual(row["direct_update_calls_by_phase"], {"setup": 1})
