"""Experimental shared-prefix executor for fixed-shape dict/list structures.

This module is deliberately independent of LensPy's public API. It supports
exact built-in dict/list containers and Field/Each paths only.
"""
from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass, field as dataclass_field
from typing import TypeAlias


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
@dataclass(frozen=True, slots=True)
class Operation:
    path: Path
    transform: Transform
    label: str = "transform"


@dataclass(slots=True)
class Stats:
    """Per-execution counters; no mutable counters are retained by a Plan."""

    dict_reads: int = 0
    list_visits: int = 0
    focuses: int = 0
    dict_rebuilds: int = 0
    list_rebuilds: int = 0


CollectRunner: TypeAlias = Callable[[object, list[list[FocusRef]], list[list[object]], Stats], None]
RebuildRunner: TypeAlias = Callable[[object, list[list[object]], list[int], Stats], object]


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


def _compile_collect(node: _Node) -> CollectRunner:
    if node.operations:
        node_index = node.index
        operation_indices = tuple(node.operations)

        def collect_leaf(
            source: object,
            by_operation: list[list[FocusRef]],
            values_by_node: list[list[object]],
            stats: Stats,
        ) -> None:
            stats.focuses += 1
            values = values_by_node[node_index]
            focus_index = len(values)
            values.append(source)
            for operation_index in operation_indices:
                by_operation[operation_index].append((node_index, focus_index))

        return collect_leaf

    runners: list[CollectRunner] = []
    for step, child in node.children.items():
        child_runner = _compile_collect(child)
        if isinstance(step, Field):
            key = step.key

            def collect_field(
                source: object,
                by_operation: list[list[FocusRef]],
                values_by_node: list[list[object]],
                stats: Stats,
                *,
                key: Hashable = key,
                child_runner: CollectRunner = child_runner,
            ) -> None:
                if type(source) is not dict:
                    raise TypeError("Field steps require an exact built-in dict")
                if key not in source:
                    raise KeyError(key)
                stats.dict_reads += 1
                child_runner(source[key], by_operation, values_by_node, stats)

            runners.append(collect_field)
        else:
            def collect_each(
                source: object,
                by_operation: list[list[FocusRef]],
                values_by_node: list[list[object]],
                stats: Stats,
                *,
                child_runner: CollectRunner = child_runner,
            ) -> None:
                if type(source) is not list:
                    raise TypeError("Each steps require an exact built-in list")
                for value in source:
                    stats.list_visits += 1
                    child_runner(value, by_operation, values_by_node, stats)

            runners.append(collect_each)

    if len(runners) == 1:
        return runners[0]
    compiled = tuple(runners)

    def collect_branch(
        source: object,
        by_operation: list[list[FocusRef]],
        values_by_node: list[list[object]],
        stats: Stats,
    ) -> None:
        for runner in compiled:
            runner(source, by_operation, values_by_node, stats)

    return collect_branch


def _compile_rebuild(node: _Node) -> RebuildRunner:
    if node.operations:
        node_index = node.index

        def rebuild_leaf(
            source: object,
            values_by_node: list[list[object]],
            cursors: list[int],
            stats: Stats,
        ) -> object:
            index = cursors[node_index]
            cursors[node_index] = index + 1
            return values_by_node[node_index][index]

        return rebuild_leaf

    children = tuple(
        (step, _compile_rebuild(child)) for step, child in node.children.items()
    )
    if not children:
        def unchanged(
            source: object,
            values_by_node: list[list[object]],
            cursors: list[int],
            stats: Stats,
        ) -> object:
            return source
        return unchanged

    kinds = {isinstance(step, Field) for step, _ in children}
    if len(kinds) != 1:
        raise ValueError("a plan node cannot branch between Field and Each container kinds")

    if True in kinds:
        if len(children) == 1:
            key = children[0][0].key
            child_runner = children[0][1]

            def rebuild_one_field(
                source: object,
                values_by_node: list[list[object]],
                cursors: list[int],
                stats: Stats,
            ) -> object:
                if type(source) is not dict:
                    raise TypeError("Field steps require an exact built-in dict")
                original = source[key]
                updated = child_runner(original, values_by_node, cursors, stats)
                if updated is original:
                    return source
                result = source.copy()
                result[key] = updated
                stats.dict_rebuilds += 1
                return result

            return rebuild_one_field

        fields = tuple((step.key, runner) for step, runner in children)

        def rebuild_fields(
            source: object,
            values_by_node: list[list[object]],
            cursors: list[int],
            stats: Stats,
        ) -> object:
            if type(source) is not dict:
                raise TypeError("Field steps require an exact built-in dict")
            result = source
            copied = False
            for key, runner in fields:
                original = source[key]
                updated = runner(original, values_by_node, cursors, stats)
                if updated is not original:
                    if not copied:
                        result = source.copy()
                        copied = True
                    result[key] = updated
            if copied:
                stats.dict_rebuilds += 1
            return result

        return rebuild_fields

    child_runner = children[0][1]

    def rebuild_each(
        source: object,
        values_by_node: list[list[object]],
        cursors: list[int],
        stats: Stats,
    ) -> object:
        if type(source) is not list:
            raise TypeError("Each steps require an exact built-in list")
        updated_items = None
        for index, original in enumerate(source):
            updated = child_runner(original, values_by_node, cursors, stats)
            if updated is not original:
                if updated_items is None:
                    updated_items = source[:index]
                updated_items.append(updated)
            elif updated_items is not None:
                updated_items.append(original)
        if updated_items is None:
            return source
        stats.list_rebuilds += 1
        return updated_items

    return rebuild_each


class SharedPlan:
    """A source-free plan that shares common Field/Each prefixes.

    Operations run in declaration order. Within one operation, callbacks run
    in depth-first traversal order. Exact duplicate paths form a sequential
    pipeline over the same focus. Prefix-overlapping paths are rejected.
    The trie is specialized into collect/rebuild closures during preparation.
    """

    __slots__ = ("operations", "_root", "_node_count", "_collect", "_rebuild")

    def __init__(self, operations: tuple[Operation, ...]) -> None:
        if not operations:
            raise ValueError("a shared plan requires at least one operation")
        root = _Node(0)
        next_index = 1
        for index, operation in enumerate(operations):
            if not operation.path:
                raise ValueError("root replacement is outside this experiment")
            next_index = _insert(root, operation.path, index, next_index)
        self.operations = operations
        self._root = root
        self._node_count = next_index
        self._collect = _compile_collect(root)
        self._rebuild = _compile_rebuild(root)

    def execute(self, source: object) -> object:
        return self.execute_with_stats(source)[0]

    def execute_with_stats(self, source: object) -> tuple[object, Stats]:
        stats = Stats()
        by_operation: list[list[FocusRef]] = [[] for _ in self.operations]
        values_by_node: list[list[object]] = [[] for _ in range(self._node_count)]
        self._collect(source, by_operation, values_by_node, stats)

        for operation, focuses in zip(self.operations, by_operation, strict=True):
            transform = operation.transform
            for node_index, focus_index in focuses:
                values = values_by_node[node_index]
                values[focus_index] = transform(values[focus_index])

        cursors = [0] * self._node_count
        result = self._rebuild(source, values_by_node, cursors, stats)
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
