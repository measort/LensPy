"""Hot-path control for the counters in the original ST-1 interpreter."""
from __future__ import annotations

import ast
import inspect

import plan


class _RemoveIncrements(ast.NodeTransformer):
    def visit_AugAssign(self, node: ast.AugAssign):
        target = node.target
        if not (
            isinstance(target, ast.Attribute)
            and isinstance(target.value, ast.Name)
            and target.value.id == "stats"
        ):
            return node
        if not (
            target.attr in plan.Stats.__dataclass_fields__
            and isinstance(node.op, ast.Add)
            and isinstance(node.value, ast.Constant)
            and node.value.value == 1
        ):
            raise ValueError("unrecognized ST-1 counter update")
        return None

    def visit_If(self, node: ast.If):
        self.generic_visit(node)
        if node.body:
            return node
        # The rebuild walkers guard their last counter with this local bool.
        if node.orelse or not isinstance(node.test, ast.Name) or node.test.id != "copied_dict":
            raise ValueError("unrecognized counter-only condition in ST-1")
        return None


def counter_free_shared_plan() -> type[plan.SharedPlan]:
    """Build a private copy once; keep the original trie, validation and loops."""
    tree = ast.parse(inspect.getsource(plan))
    definitions = {"SharedPlan", "_collect", "_rebuild", "_pure_fuse"}
    tree.body = [
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)) and node.name in definitions
    ]
    if {node.name for node in tree.body} != definitions:
        raise ValueError("ST-1 interpreter structure changed")
    _RemoveIncrements().visit(tree)
    namespace = vars(plan).copy()
    exec(compile(tree, "<ST-1 without counter increments>", "exec"), namespace)
    return namespace["SharedPlan"]
