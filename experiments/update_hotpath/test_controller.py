"""Controls for within-block workload matching and paired timing summaries."""

import unittest
from copy import deepcopy

import paired


def measurement(elapsed, count):
    return {
        "checks": {"output": "same"},
        "provenance": {"fixture": "same"},
        "timings": {"hot": {"elapsed_ns": elapsed, "operations": count}},
    }


class ControllerTests(unittest.TestCase):
    def test_every_lane_at_every_position_in_each_cycle(self):
        lanes = ["public", "residual", "matched", "handwritten"]
        orders = paired.schedule(lanes, 12, 20261202)
        self.assertEqual(orders, paired.schedule(lanes, 12, 20261202))
        self.assertEqual(len(orders), 12)
        for row in orders:
            self.assertCountEqual(row, lanes)
        for offset in (0, 4, 8):
            for position in zip(*orders[offset : offset + 4], strict=True):
                self.assertCountEqual(position, lanes)

    def test_reject_mismatched_results_counts_and_sources(self):
        original = measurement(40, 2)
        for key, field in (
            ("checks", "output"),
            ("timings", "hot"),
            ("provenance", "fixture"),
        ):
            with self.subTest(key=key):
                changed = deepcopy(original)
                if key == "timings":
                    changed[key][field]["operations"] += 1
                else:
                    changed[key][field] = "different"
                with self.assertRaises(ValueError):
                    paired.validate_block({"a": original, "b": changed})

    def test_contrast_pairs_within_block_before_taking_median(self):
        blocks = [
            {"arms": {"a": measurement(a, n), "b": measurement(b, n)}}
            for a, b, n in ((100, 50, 1), (200, 600, 2), (10000, 7500, 10))
        ]
        summary = paired.summarize(blocks, ["a", "b"])["hot"]
        self.assertEqual(summary["lane_median_ns_per_op"], {"a": 100, "b": 300})
        contrast = summary["contrasts"]["b_vs_a"]
        self.assertEqual(contrast["median_delta_pct"], -25)
        self.assertEqual(contrast["median_delta_ns"], -50)
        self.assertEqual(contrast["alt_faster_blocks"], 2)
        self.assertEqual(contrast["delta_pct_interval"]["nominal_coverage"], 0.75)
