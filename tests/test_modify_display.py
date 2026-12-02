"""Regression contracts for memoizing a passive synchronous modify display."""

import inspect
import pickle
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import fields, replace
from threading import Barrier
from unittest.mock import patch

from lenspy import custom_lens, item
from lenspy._display import Description
from lenspy.optics import PPrism


def identity_recipe(_algebra, body):
    return body


class ModifyDisplayTests(unittest.TestCase):
    def test_only_composite_modify_warms_the_cache(self):
        optic = item("a", dict) >> item("b", int)
        expected = optic._description.render()
        repr(optic)
        optic.set(2)
        self.assertFalse(hasattr(optic, "_modify_display"))
        calls = []
        render = Description.render

        def counted(node, limit=16):
            calls.append(limit)
            return render(node, limit)

        with patch.object(Description, "render", counted):
            one, two = optic.modify(str), optic.modify(str)
            self.assertEqual(calls, [16])
            self.assertEqual(repr(one), repr(two))
            self.assertIn(expected, repr(one))
            self.assertEqual(optic._description.render(1), "item('a') >> ...")
            source = {"a": {"b": 3}, "metadata": []}
            result = one(source)
            self.assertEqual(result, {"a": {"b": "3"}, "metadata": []})
            self.assertIs(result["metadata"], source["metadata"])
            self.assertEqual(source["a"]["b"], 3)
        leaf = item("a", dict)
        leaf.modify(str)
        self.assertFalse(hasattr(leaf, "_modify_display"))
        self.assertFalse(hasattr(optic >> leaf, "_modify_display"))

    def test_dynamic_root_and_nested_reads_are_preserved(self):
        events = []

        class DynamicRoot(Description):
            def render(self, limit=16):
                events.append("root")
                return str(len(events))

        class DynamicChild(Description):
            def __getattribute__(self, name):
                if name == "label":
                    events.append("child")
                    return str(len(events))
                return super().__getattribute__(name)

        for root in (DynamicRoot(), Description("prefix").then(DynamicChild())):
            optic = replace(item("a", dict), _description=root)
            events.clear()
            expected = [root.render(), root.render()]
            expected_events = events.copy()
            events.clear()
            updates = [optic.modify(str), optic.modify(str)]
            self.assertEqual(events, expected_events)
            for update, text in zip(updates, expected, strict=True):
                self.assertIn(f"{text}, modify=", repr(update))
            self.assertFalse(hasattr(optic, "_modify_display"))

    def test_custom_recipe_runs_before_render_including_failed_bindings(self):
        events = []

        def recipe(_algebra, body):
            events.append("prepare")
            return body

        optic = custom_lens(recipe, name="custom") >> item("x", int)
        first, second = optic.modify(str), optic.modify(str)
        self.assertEqual([first({"x": 1}), second({"x": 2})], [{"x": "1"}, {"x": "2"}])
        self.assertEqual(events, ["prepare", "prepare"])
        invalid = replace(optic, _description=Description("ok").then(Description(42)))
        for _ in range(2):
            with self.assertRaisesRegex(TypeError, "description label must be a string"):
                invalid.modify(str)
        self.assertEqual(events, ["prepare"] * 4)
        self.assertFalse(hasattr(invalid, "_modify_display"))

    def test_racing_first_modifies_return_independent_complete_updates(self):
        optic = item("a", dict) >> item("b", int)
        render = Description.render
        barrier = Barrier(4, timeout=10)

        def overlap(node, limit=16):
            text = render(node, limit)
            barrier.wait()
            return text

        def bind(i):
            return optic.modify(lambda value: value + i)

        with patch.object(Description, "render", overlap):
            with ThreadPoolExecutor(max_workers=4) as pool:
                updates = list(pool.map(bind, range(4)))
        self.assertEqual([u({"a": {"b": 1}})["a"]["b"] for u in updates], [1, 2, 3, 4])
        self.assertEqual(optic._modify_display, optic._description.render())

    def test_original_dataclass_state_remains_compatible(self):
        root = Description("a").then(Description("b"))
        prism = PPrism(identity_recipe, root, str, int)
        self.assertEqual(
            [f.name for f in fields(prism)],
            ["_recipe", "_description", "_visit", "_slot_plan", "_match", "_build"],
        )
        self.assertNotIn("_modify_display", inspect.signature(PPrism).parameters)
        prism.modify(str)
        restored = pickle.loads(pickle.dumps(prism))
        self.assertFalse(hasattr(restored, "_modify_display"))
        self.assertEqual(restored._description.render(), "a >> b")
        self.assertIs(restored._match, str)
        self.assertIs(restored._build, int)
        self.assertEqual(restored.modify(str)(2), "2")
