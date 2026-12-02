"""Experimental shared-prefix executor for fixed-shape dict/list structures.

This module is deliberately independent of LensPy's public API. It supports
exact built-in dict/list containers and Field/Each paths only.
"""
from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass, field as dataclass_field
from typing import Literal, TypeAlias


@dataclass(frozen=True, slots=True)
class Field:
    key: Hashable


@dataclass(frozen=True, slots=True)
class Each:
    pass


EACH = Each()
Step: TypeAlias = Field | Each
Path: TypeAlias = tuple[Step, ...]
Transform: TypeAlias = Callable[[object], object]
FocusRef: TypeAlias = tuple[int, int]
Strategy: TypeAlias = Literal["stage", "pure_fusion"]


@dataclass(frozen=True, slots=True)
class Operation:
    path: Path
    transform: Transform
    label: str = "transform"
    assume_pure_total: bool = False


@dataclass(slots=True)
class Stats:
    """Per-execution counters; no mutable counters are retained by a Plan."""

    dict_reads: int = 0
    list_visits: int = 0
    focuses: int = 0
    dict_rebuilds: int = 0
    list_rebuilds: int = 0


@dataclass(slots=True)
class _Node:
    index: int
    children: dict[Step, _Node] = dataclass_field(default_factory=dict)
    operations: list[int] = dataclass_field(default_factory=list)


def _insert(root: _Node, path: Path, operation_index: int, next_index: int) -> int:
    node = root
    for step in path:
        if node.operations:
            raise ValueError("an operation path cannot contain another operation path")
        child = node.children.get(step)
        if child is None:
            child = _Node(next_index)
            next_index += 1
            node.children[step] = child
        node = child
    if node.children:
        raise ValueError("an operation path cannot be a prefix of another path")
    node.operations.append(operation_index)
    return next_index


def _collect(
    node: _Node,
    source: object,
    by_operation: list[list[FocusRef]],
    values_by_node: list[list[object]],
    stats: Stats,
) -> None:
    if node.operations:
        stats.focuses += 1
        values = values_by_node[node.index]
        focus_index = len(values)
        values.append(source)
        for operation_index in node.operations:
            by_operation[operation_index].append((node.index, focus_index))
        return

    for step, child in node.children.items():
        if isinstance(step, Field):
            if type(source) is not dict:
                raise TypeError("Field steps require an exact built-in dict")
            if step.key not in source:
                raise KeyError(step.key)
            stats.dict_reads += 1
            _collect(child, source[step.key], by_operation, values_by_node, stats)
        else:
            if type(source) is not list:
                raise TypeError("Each steps require an exact built-in list")
            for value in source:
                stats.list_visits += 1
                _collect(child, value, by_operation, values_by_node, stats)


def _rebuild(
    node: _Node,
    source: object,
    values_by_node: list[list[object]],
    cursors: list[int],
    stats: Stats,
) -> object:
    if node.operations:
        index = cursors[node.index]
        cursors[node.index] = index + 1
        return values_by_node[node.index][index]
    if not node.children:
        return source

    result = source
    copied_dict = False
    for step, child in node.children.items():
        if isinstance(step, Field):
            if type(source) is not dict:
                raise TypeError("Field steps require an exact built-in dict")
            original = source[step.key]
            updated = _rebuild(child, original, values_by_node, cursors, stats)
            if updated is not original:
                if not copied_dict:
                    result = source.copy()
                    copied_dict = True
                result[step.key] = updated
        else:
            if type(source) is not list:
                raise TypeError("Each steps require an exact built-in list")
            updated_items = None
            for index, original in enumerate(source):
                updated = _rebuild(child, original, values_by_node, cursors, stats)
                if updated is not original:
                    if updated_items is None:
                        updated_items = source[:index]
                    updated_items.append(updated)
                elif updated_items is not None:
                    updated_items.append(original)
            if updated_items is not None:
                result = updated_items
                stats.list_rebuilds += 1

    if copied_dict:
        stats.dict_rebuilds += 1
    return result


def _pure_fuse(
    node: _Node, source: object, operations: tuple[Operation, ...], stats: Stats
) -> object:
    """One-pass focus-major executor; only valid for declared pure, total edits."""
    if node.operations:
        stats.focuses += 1
        value = source
        for operation_index in node.operations:
            value = operations[operation_index].transform(value)
        return value
    if not node.children:
        return source

    result = source
    copied_dict = False
    for step, child in node.children.items():
        if isinstance(step, Field):
            if type(source) is not dict:
                raise TypeError("Field steps require an exact built-in dict")
            if step.key not in source:
                raise KeyError(step.key)
            stats.dict_reads += 1
            original = source[step.key]
            updated = _pure_fuse(child, original, operations, stats)
            if updated is not original:
                if not copied_dict:
                    result = source.copy()
                    copied_dict = True
                result[step.key] = updated
        else:
            if type(source) is not list:
                raise TypeError("Each steps require an exact built-in list")
            updated_items = None
            for index, original in enumerate(source):
                stats.list_visits += 1
                updated = _pure_fuse(child, original, operations, stats)
                if updated is not original:
                    if updated_items is None:
                        updated_items = source[:index]
                    updated_items.append(updated)
                elif updated_items is not None:
                    updated_items.append(original)
            if updated_items is not None:
                result = updated_items
                stats.list_rebuilds += 1

    if copied_dict:
        stats.dict_rebuilds += 1
    return result


class SharedPlan:
    """A source-free plan that shares common Field/Each prefixes.

    The default stage strategy preflights focuses, then runs operations in
    declaration order and focuses in depth-first order. Exact duplicate paths
    form a sequential pipeline over the same focus.

    pure_fusion traverses and rebuilds in one pass, changing callback scheduling
    to focus-major order. It requires every operation to explicitly assert
    assume_pure_total=True. This is a caller contract, not a property inferred
    or verified by Python.
    """

    __slots__ = ("operations", "strategy", "_root", "_node_count")

    def __init__(
        self,
        operations: tuple[Operation, ...],
        *,
        strategy: Strategy = "stage",
    ) -> None:
        if not operations:
            raise ValueError("a shared plan requires at least one operation")
        if strategy not in ("stage", "pure_fusion"):
            raise ValueError(f"unknown execution strategy: {strategy!r}")
        if strategy == "pure_fusion" and not all(
            operation.assume_pure_total for operation in operations
        ):
            raise ValueError("pure_fusion requires assume_pure_total=True on every operation")
        root = _Node(0)
        next_index = 1
        for index, operation in enumerate(operations):
            if not operation.path:
                raise ValueError("root replacement is outside this experiment")
            next_index = _insert(root, operation.path, index, next_index)
        self.operations = operations
        self.strategy = strategy
        self._root = root
        self._node_count = next_index

    def execute(self, source: object) -> object:
        return self.execute_with_stats(source)[0]

    def execute_with_stats(self, source: object) -> tuple[object, Stats]:
        stats = Stats()
        if self.strategy == "pure_fusion":
            result = _pure_fuse(self._root, source, self.operations, stats)
            return result, stats

        by_operation: list[list[FocusRef]] = [[] for _ in self.operations]
        values_by_node: list[list[object]] = [[] for _ in range(self._node_count)]
        _collect(self._root, source, by_operation, values_by_node, stats)

        for operation, focuses in zip(self.operations, by_operation, strict=True):
            transform = operation.transform
            for node_index, focus_index in focuses:
                values = values_by_node[node_index]
                values[focus_index] = transform(values[focus_index])

        cursors = [0] * self._node_count
        result = _rebuild(self._root, source, values_by_node, cursors, stats)
        return result, stats


def apply_sequential(
    source: object, operations: tuple[Operation, ...]
) -> tuple[object, Stats]:
    """Reference implementation: traverse and rebuild once per operation."""
    stats = Stats()

    def visit(value: object, path: Path, depth: int, transform: Transform) -> object:
        if depth == len(path):
            stats.focuses += 1
            return transform(value)
        step = path[depth]
        if isinstance(step, Field):
            if type(value) is not dict:
                raise TypeError("Field steps require an exact built-in dict")
            if step.key not in value:
                raise KeyError(step.key)
            stats.dict_reads += 1
            original = value[step.key]
            updated = visit(original, path, depth + 1, transform)
            if updated is original:
                return value
            result = value.copy()
            result[step.key] = updated
            stats.dict_rebuilds += 1
            return result
        if type(value) is not list:
            raise TypeError("Each steps require an exact built-in list")
        updated_items = None
        for index, original in enumerate(value):
            stats.list_visits += 1
            updated = visit(original, path, depth + 1, transform)
            if updated is not original:
                if updated_items is None:
                    updated_items = value[:index]
                updated_items.append(updated)
            elif updated_items is not None:
                updated_items.append(original)
        if updated_items is None:
            return value
        stats.list_rebuilds += 1
        return updated_items

    result = source
    for operation in operations:
        result = visit(result, operation.path, 0, operation.transform)
    return result, stats
