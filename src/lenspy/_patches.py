"""Prepare disjoint changes and rebuild each addressed parent once."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Hashable
from dataclasses import dataclass
from dataclasses import field as data_field
from typing import Any, Generic, TypeVar, cast

from ._async import AsyncAction
from ._checked import FAILED, Run
from ._engine import ABSENT, Action, plain_dict, plain_list
from .operations import AsyncUpdate
from .results import (
    Invalid,
    MissingStructure,
    Path,
    Segment,
    Valid,
    Validated,
    ValidationRejected,
    _path_repr,  # pyright: ignore[reportPrivateUsage]
)

type Rebuild = Callable[[Any, dict[Hashable, Any]], Any]


@dataclass(frozen=True, slots=True, repr=False)
class Slot:
    segment: Segment
    lookup: Action
    rebuild: Rebuild

    def __repr__(self) -> str:
        return f"Slot(path={_path_repr((self.segment,))})"


type SlotPlan = Slot | tuple[SlotPlan, SlotPlan]


def flatten_slots(plan: SlotPlan) -> tuple[Slot, ...]:
    pending = [plan]
    slots: list[Slot] = []
    while pending:
        entry = pending.pop()
        if isinstance(entry, Slot):
            slots.append(entry)
        else:
            left, right = entry
            pending.extend((right, left))
    return tuple(slots)


def replace_items(source: Any, changes: dict[Hashable, Any]) -> dict[Any, Any]:
    result = plain_dict(source).copy()
    result.update(changes)
    return result


def replace_indices(source: Any, changes: dict[Hashable, Any]) -> list[Any]:
    result = plain_list(source, "at_index").copy()
    for index, replacement in changes.items():
        result[cast(int, index)] = replacement
    return result


S = TypeVar("S")


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Edit(Generic[S]):
    """A typed, source-free edit created by a Lens."""

    _slots: tuple[Slot, ...]
    _apply: Action
    _description: str

    def __repr__(self) -> str:
        return f"Edit({self._description})"


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class AsyncEdit(Generic[S]):
    """A source-free edit whose focus callback is explicitly awaited."""

    _slots: tuple[Slot, ...]
    _apply: AsyncAction
    _description: str

    def __repr__(self) -> str:
        return f"AsyncEdit({self._description})"


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class Patch[S]:
    """A reusable atomic update over existing, disjoint positions."""

    _run: Callable[[S], Validated[S]]
    _description: str

    def __call__(self, source: S, /) -> Validated[S]:
        return self._run(source)

    def compile(self) -> Patch[S]:
        return self

    def __repr__(self) -> str:
        return f"Patch({self._description})"


@dataclass(slots=True, eq=False, repr=False)
class _Node:
    index: int
    path: Path
    children: dict[Hashable, _Node] = data_field(
        default_factory=lambda: dict[Hashable, _Node]()
    )
    rebuild: Rebuild | None = None
    edited: bool = False

    def __repr__(self) -> str:
        return (
            f"PatchNode(index={self.index}, path={_path_repr(self.path)}, "
            f"children={len(self.children)}, edited={self.edited!r})"
        )


type _ReadSlot = tuple[int, Slot, Path]


def _insert(root: _Node, slots: tuple[Slot, ...], reads: list[_ReadSlot]) -> _Node:
    node = root
    for slot in slots:
        if node.edited:
            raise ValueError(f"overlapping patch edit at {_path_repr(node.path)}")
        if node.rebuild is not None and node.rebuild is not slot.rebuild:
            raise ValueError(f"incompatible patch addresses at {_path_repr(node.path)}")
        node.rebuild = slot.rebuild
        # Each parent uses one rebuild primitive. Match its keys with the
        # container's own equality, including identical non-reflexive keys.
        key = slot.segment.value
        child = node.children.get(key)
        if child is None:
            path = (*node.path, slot.segment)
            reads.append((node.index, slot, path))
            child = _Node(len(reads), path)
            node.children[key] = child
        node = child
    if node.edited or node.children:
        raise ValueError(f"overlapping patch edit at {_path_repr(node.path)}")
    node.edited = True
    return node


def _commit(node: _Node, values: list[Any], state: Run) -> Any:
    rebuild = node.rebuild
    if rebuild is None:
        return values[node.index]
    changes: dict[Hashable, Any] = {}
    failed = False
    for key, child in node.children.items():
        candidate = _commit(child, values, state)
        if candidate is FAILED:
            failed = True
        else:
            changes[key] = candidate
    if failed:
        return FAILED
    return state.call2(node.path, rebuild, values[node.index], changes)


def _prepare_plan[S](
    entries: tuple[Edit[S] | AsyncEdit[S], ...],
    *,
    asynchronous: bool,
) -> tuple[_Node, list[_ReadSlot], list[tuple[_Node, Action]], str]:
    root = _Node(0, ())
    reads: list[_ReadSlot] = []
    writes: list[tuple[_Node, Action]] = []
    for edit in entries:
        apply = edit._apply  # pyright: ignore[reportPrivateUsage]
        if isinstance(edit, AsyncEdit):
            if not asynchronous:
                raise TypeError("async patch edits require patch_async()")
        elif asynchronous:
            apply = _lift_sync(apply)
        writes.append((_insert(root, edit._slots, reads), apply))  # pyright: ignore[reportPrivateUsage]
    labels = [edit._description for edit in entries[:8]]  # pyright: ignore[reportPrivateUsage]
    if len(entries) > 8:
        labels.append("...")
    return root, reads, writes, ", ".join(labels)


def _read_values(
    source: Any, reads: list[_ReadSlot], state: Run
) -> list[Any] | Invalid:
    # Resolve every address before creating any edit awaitable or calling
    # any synchronous edit. The shared plan holds no source or values.
    call = state.call1
    values: list[Any] = [source]
    for parent_index, slot, path in reads:
        value = call(path, slot.lookup, values[parent_index])
        if value is ABSENT:
            return Invalid((MissingStructure(path),))
        if value is FAILED:
            return Invalid(tuple(state.issues))
        values.append(value)
    return values


def _validation_outcome(outcome: Any, state: Run) -> Validated[Any]:
    if outcome is FAILED:
        return Invalid(tuple(state.issues))
    if not isinstance(outcome, (Valid, Invalid)):
        raise TypeError("patch validator must return Valid or Invalid")
    return outcome  # pyright: ignore[reportUnknownVariableType]


def patch[S](
    first: Edit[S],
    /,
    *edits: Edit[S],
    validate: Callable[[S], Validated[S]] | None = None,
) -> Patch[S]:
    """Resolve original values, evaluate edits, then validate the final candidate."""
    root, reads, writes, description = _prepare_plan(
        (first, *edits), asynchronous=False
    )

    def run(source: S) -> Validated[S]:
        state = Run(accumulate=True)
        values = _read_values(source, reads, state)
        if isinstance(values, Invalid):
            return values
        call = state.call1
        for node, apply in writes:
            value = call(node.path, apply, values[node.index])
            if value is FAILED:
                return Invalid(tuple(state.issues))
            values[node.index] = value

        candidate = _commit(root, values, state)
        if state.issues:
            return Invalid(tuple(state.issues))
        if validate is None:
            return Valid(cast(S, candidate))
        return _validation_outcome(call((), validate, candidate), state)

    return Patch(run, description)


def _lift_sync(fn: Action) -> AsyncAction:
    # Select the edit/validator representation at preparation, not by testing
    # the value it returns. An awaitable can itself be an ordinary payload.
    async def apply(value: Any) -> Any:
        return fn(value)

    return apply


def patch_async[S](
    first: Edit[S] | AsyncEdit[S],
    /,
    *edits: Edit[S] | AsyncEdit[S],
    validate: Callable[[S], Validated[S]] | None = None,
    validate_async: Callable[[S], Awaitable[Validated[S]]] | None = None,
) -> AsyncUpdate[S, Validated[S]]:
    """Await edits in declaration order, then rebuild the same Patch plan."""
    if validate is not None and validate_async is not None:
        raise ValueError("provide validate or validate_async, not both")
    validator = _lift_sync(validate) if validate is not None else validate_async
    root, reads, writes, description = _prepare_plan(
        (first, *edits), asynchronous=True
    )

    async def run(source: S) -> Validated[S]:
        state = Run(accumulate=True)
        values = _read_values(source, reads, state)
        if isinstance(values, Invalid):
            return values
        for node, apply in writes:
            try:
                value = await apply(values[node.index])
            except ValidationRejected as error:
                value = state.reject(node.path, tuple(error.failures))
            if value is FAILED:
                return Invalid(tuple(state.issues))
            values[node.index] = value

        candidate = _commit(root, values, state)
        if state.issues:
            return Invalid(tuple(state.issues))
        if validator is None:
            return Valid(cast(S, candidate))
        try:
            outcome = await validator(candidate)
        except ValidationRejected as error:
            outcome = state.reject((), tuple(error.failures))
        return _validation_outcome(outcome, state)

    return AsyncUpdate(run, f"patch_async({description})")
