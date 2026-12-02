"""Specialize a common Field/Each prefix and a row of sibling string fields.

Preparation builds one callable per prefix step and straight-line Python for
each row. No input, mutable execution buffers, or ST-1 trie is retained.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any, Literal

from plan import Each, Field, Operation, Path, Strategy, Transform


def _field_step(key: str, inner: Callable) -> Callable:
    def visit(source, state):
        if type(source) is not dict:
            raise TypeError("Field steps require an exact built-in dict")
        original = source[key]
        updated = inner(original, state)
        if updated is original:
            return source
        result = source.copy()
        result[key] = updated
        return result

    return visit


def _each_step(inner: Callable) -> Callable:
    def visit(source, state):
        if type(source) is not list:
            raise TypeError("Each steps require an exact built-in list")
        result = source
        for index, original in enumerate(source):
            updated = inner(original, state)
            if updated is not original:
                if result is source:
                    result = source.copy()
                result[index] = updated
        return result

    return visit


def _specialize_prefix(prefix: Path, kernel: Callable) -> Callable:
    for step in reversed(prefix):
        kernel = (
            _field_step(step.key, kernel)
            if isinstance(step, Field)
            else _each_step(kernel)
        )
    return kernel


def _row_kernel(
    pipelines: dict[str, list[Transform]],
    phase: Literal["collect", "rebuild", "pure_fusion"],
) -> Callable:
    # Only internal names and integer slots enter the template. Bind arbitrary
    # key spellings and callback objects as data, without interpolating them.
    bindings: dict[str, Any] = {}
    lines = [
        "def kernel(row, state):",
        "    if type(row) is not dict:",
        "        raise TypeError('Field steps require an exact built-in dict')",
        "    result = row",
    ]
    for slot, (key, transforms) in enumerate(pipelines.items()):
        bindings[f"k{slot}"] = key
        lines.append(f"    original = row[k{slot}]")
        if phase == "collect":
            lines.append(f"    state[{slot}].append(original)")
            continue
        if phase == "rebuild":
            lines.append(f"    updated = next(state[{slot}])")
        else:
            lines.append("    updated = original")
            for index, transform in enumerate(transforms):
                name = f"f{slot}_{index}"
                bindings[name] = transform
                lines.append(f"    updated = {name}(updated)")
        lines.extend(
            [
                "    if updated is not original:",
                "        if result is row:",
                "            result = row.copy()",
                f"        result[k{slot}] = updated",
            ]
        )
    lines.append("    return result")
    exec(compile("\n".join(lines), f"<st2-{phase}>", "exec"), bindings)
    return bindings.pop("kernel")


def compile_program(
    operations: tuple[Operation, ...], *, strategy: Strategy = "stage"
) -> Transform:
    """Prepare a source-free callable for a fixed-shape tree of built-in containers.

    Traversed mappings have ordinary string keys. Stage preflights every row,
    runs operations in declaration order, and rebuilds once.
    Callbacks may report effects or raise, but must leave the
    input and its shape intact. Fusion visits rows in depth-first order and
    groups callbacks by sibling field. It requires the caller to assert that
    each callback is pure, total, non-mutating, and independent across leaves.
    Both strategies chain duplicate fields in declaration order.
    """
    if not operations:
        raise ValueError("a structural program requires at least one operation")
    if strategy not in ("stage", "pure_fusion"):
        raise ValueError(f"unknown execution strategy: {strategy!r}")
    if strategy == "pure_fusion" and any(
        op.assume_pure_total is not True for op in operations
    ):
        raise ValueError(
            "pure_fusion requires assume_pure_total=True on every operation"
        )

    prefix = operations[0].path[:-1]
    pipelines: dict[str, list[Transform]] = {}
    slots: dict[str, int] = {}
    schedule = []
    for op in operations:
        if not op.path or not isinstance(op.path[-1], Field):
            raise ValueError("operation paths must end in a Field")
        for step in op.path:
            if isinstance(step, Field) and type(step.key) is str:
                continue
            if not isinstance(step, Each):
                raise ValueError("only string Field keys and Each steps are supported")
        if op.path[:-1] != prefix:
            raise ValueError(
                "operation paths must share the same prefix up to their leaf fields"
            )
        key = op.path[-1].key
        slot = slots.setdefault(key, len(slots))
        pipelines.setdefault(key, []).append(op.transform)
        schedule.append((slot, op.transform))

    if strategy == "pure_fusion":
        fuse = _specialize_prefix(prefix, _row_kernel(pipelines, "pure_fusion"))
        return lambda source: fuse(source, None)

    collect = _specialize_prefix(prefix, _row_kernel(pipelines, "collect"))
    rebuild = _specialize_prefix(prefix, _row_kernel(pipelines, "rebuild"))
    field_count = len(pipelines)

    def run_stage(source: object) -> object:
        columns: list[list[object]] = [[] for _ in range(field_count)]
        collect(source, columns)
        for slot, transform in schedule:
            column = columns[slot]
            for index, original in enumerate(column):
                column[index] = transform(original)
        cursors: tuple[Iterator[object], ...] = tuple(map(iter, columns))
        return rebuild(source, cursors)

    return run_stage
