"""Sequential async Result and accumulating validation interpretations."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, cast

from ._checked import FAILED, Run, _Abort
from ._engine import (
    ABSENT,
    Action,
    Backend,
    Put,
    Recipe,
    Walk,
    lookup_item,
    plain_list,
    put_item,
)
from .results import (
    Err,
    Hit,
    Invalid,
    Miss,
    MissingStructure,
    NonMatch,
    Ok,
    Path,
    Segment,
    Valid,
    ValidationRejected,
)

type _AsyncProgram = Callable[[Any, Path, Run], Awaitable[Any]]
type _Instruction = tuple[
    Literal["pure", "effect", "map", "lift2"], Any, Any, Any, Path
]


def _prepend_reversed(previous: Any, value: Any) -> tuple[Any, Any]:
    return value, previous


def _finish_reversed(chain: Any) -> list[Any]:
    result: list[Any] = []
    while chain is not None:
        value, chain = chain
        result.append(value)
    result.reverse()
    return result


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class _Deferred:
    app: _AsyncCheckedApp
    index: int

    def __repr__(self) -> str:
        return f"AsyncCheckedValue(index={self.index})"


class _AsyncCheckedApp:
    """Record a synchronous walk, then await its effects in operation order."""

    __slots__ = ("_steps", "_state", "_path")

    def __init__(self, state: Run, path: Path) -> None:
        self._steps: list[_Instruction] = []
        self._state = state
        self._path = path

    def _add(
        self,
        kind: Literal["pure", "effect", "map", "lift2"],
        operation: Any,
        first: Any = None,
        second: Any = None,
        path: Path | None = None,
    ) -> _Deferred:
        index = len(self._steps)
        self._steps.append(
            (kind, operation, first, second, self._path if path is None else path)
        )
        return _Deferred(self, index)

    def _index(self, value: _Deferred) -> int:
        if type(value) is not _Deferred or value.app is not self:
            raise TypeError("a walk must use values from its current Applicative")
        return value.index

    def pure(self, value: Any) -> _Deferred:
        return self._add("pure", value)

    def effect(
        self, body: _AsyncProgram, value: Any, path: Path
    ) -> _Deferred:
        return self._add("effect", body, value, path, path)

    def map(self, fn: Action, value: _Deferred) -> _Deferred:
        return self._add("map", fn, self._index(value))

    def lift2(
        self, fn: Put, left: _Deferred, right: _Deferred
    ) -> _Deferred:
        return self._add("lift2", fn, self._index(left), self._index(right))

    async def run(self, output: _Deferred) -> Any:
        index = self._index(output)
        values: list[Any] = []
        for kind, operation, first, second, path in self._steps:
            if kind == "pure":
                value = operation
            elif kind == "effect":
                if not self._state.accumulate and self._state.issues:
                    value = FAILED
                else:
                    value = await operation(first, second, self._state)
            elif kind == "map":
                previous = values[first]
                value = (
                    FAILED
                    if previous is FAILED
                    else self._state.call(path, operation, previous)
                )
            else:
                left, right = values[first], values[second]
                value = (
                    FAILED
                    if left is FAILED or right is FAILED
                    else self._state.call(path, operation, left, right)
                )
            values.append(value)
        return values[index]

    def __repr__(self) -> str:
        return f"AsyncCheckedApplicative(steps={len(self._steps)})"


class _AsyncCheckedP:
    """Reference checked interpretation over the existing optic recipe."""

    __slots__ = ("_accumulate", "_require_match")

    def __init__(self, *, accumulate: bool, require_match: bool) -> None:
        self._accumulate = accumulate
        self._require_match = require_match

    def __repr__(self) -> str:
        return (
            "AsyncCheckedP("
            f"accumulate={self._accumulate!r}, "
            f"require_match={self._require_match!r})"
        )

    def dimap(
        self, before: Action, after: Action, body: _AsyncProgram
    ) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            focus = state.call(path, before, source)
            if focus is FAILED:
                return FAILED
            replacement = await body(focus, path, state)
            if replacement is FAILED:
                return FAILED
            return state.call(path, after, replacement)

        return run

    def first(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(pair: Any, path: Path, state: Run) -> Any:
            replacement = await body(pair[0], path, state)
            return FAILED if replacement is FAILED else (replacement, pair[1])

        return run

    def right(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(choice: Any, path: Path, state: Run) -> Any:
            if isinstance(choice, Miss):
                if self._require_match:
                    return state.reject(path, NonMatch(()))
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                replacement = await body(
                    cast("Hit[object]", choice).value, path, state
                )
                return FAILED if replacement is FAILED else Hit(replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            app = _AsyncCheckedApp(state, path)
            ordinal = 0

            def effect(value: Any) -> _Deferred:
                nonlocal ordinal
                focus_path = (*path, Segment("visit", ordinal))
                ordinal += 1
                return app.effect(body, value, focus_path)

            output = state.call(path, walk, app, effect, source)
            if output is FAILED:
                return FAILED
            return await app.run(output)

        return run

    def lens(
        self,
        get: Action,
        put: Put,
        body: _AsyncProgram,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> _AsyncProgram:
        read = get if lookup is None else lookup

        async def run(source: Any, path: Path, state: Run) -> Any:
            focus_path = path if segment is None else (*path, segment)
            value = state.call(focus_path, read, source)
            if value is ABSENT:
                return state.reject(focus_path, MissingStructure(()))
            if value is FAILED:
                return FAILED
            replacement = await body(value, focus_path, state)
            if replacement is FAILED:
                return FAILED
            return state.call(path, put, source, replacement)

        return run

    def _choice(
        self,
        match: Action,
        put: Put,
        body: _AsyncProgram,
        segment: Segment | None,
    ) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            focus_path = path if segment is None else (*path, segment)
            matched = state.call(focus_path, match, source)
            if matched is FAILED:
                return FAILED
            if isinstance(matched, Miss):
                if self._require_match:
                    return state.reject(focus_path, NonMatch(()))
                return cast("Miss[object]", matched).value
            if isinstance(matched, Hit):
                replacement = await body(
                    cast("Hit[object]", matched).value, focus_path, state
                )
                if replacement is FAILED:
                    return FAILED
                return state.call(path, put, source, replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def prism(
        self,
        match: Action,
        build: Action,
        body: _AsyncProgram,
        *,
        segment: Segment | None = None,
    ) -> _AsyncProgram:
        return self._choice(match, lambda _, value: build(value), body, segment)

    def affine(
        self,
        match: Action,
        put: Put,
        body: _AsyncProgram,
        *,
        segment: Segment | None = None,
    ) -> _AsyncProgram:
        return self._choice(match, put, body, segment)

    def item(self, key: Any, body: _AsyncProgram) -> _AsyncProgram:
        return self.lens(
            lambda source: lookup_item(source, key),
            lambda source, value: put_item(source, key, value),
            body,
            segment=Segment("key", key),
        )

    def each_list(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            values = plain_list(source)
            if not values:
                return values
            app = _AsyncCheckedApp(state, path)
            accumulated = app.pure(None)
            for index, value in enumerate(values):
                effect = app.effect(
                    body, value, (*path, Segment("index", index))
                )
                accumulated = app.lift2(
                    _prepend_reversed, accumulated, effect
                )
            return await app.run(app.map(_finish_reversed, accumulated))

        return run


class _AsyncCheckedFastP(_AsyncCheckedP):
    """Direct list loop; no per-execution Applicative tape."""

    __slots__ = ()

    def each_list(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            values = plain_list(source)
            if not values:
                return values
            updated: list[Any] = []
            failed = False
            for index, value in enumerate(values):
                replacement = await body(
                    value, (*path, Segment("index", index)), state
                )
                if replacement is FAILED:
                    if not state.accumulate:
                        return FAILED
                    failed = True
                else:
                    updated.append(replacement)
            return FAILED if failed else updated

        return run


def prepare_async_checked(
    recipe: Recipe,
    action: Callable[[Any], Awaitable[Any]],
    *,
    accumulate: bool,
    require_match: bool,
    backend: Backend = "fast",
) -> Callable[[Any], Awaitable[Any]]:
    """Prepare a sequential async Result or accumulating Validated program."""

    if backend == "fast":
        interpreter: _AsyncCheckedP = _AsyncCheckedFastP(
            accumulate=accumulate, require_match=require_match
        )
    elif backend == "reference":
        interpreter = _AsyncCheckedP(
            accumulate=accumulate, require_match=require_match
        )
    else:
        raise ValueError(f"unknown update backend: {backend!r}")

    async def focus(value: Any, path: Path, state: Run) -> Any:
        try:
            outcome = await action(value)
        except ValidationRejected as error:
            return state.reject(path, *error.failures)

        if accumulate:
            if isinstance(outcome, Valid):
                return cast("Valid[object]", outcome).value
            if isinstance(outcome, Invalid):
                return state.reject(path, *outcome.errors)
            raise TypeError("validation callback must return Valid or Invalid")

        if isinstance(outcome, Ok):
            return cast("Ok[object]", outcome).value
        if isinstance(outcome, Err):
            return state.reject(path, outcome.error)
        raise TypeError("Result callback must return Ok or Err")

    program = recipe(interpreter, focus)
    if not callable(program):
        raise TypeError("an optic recipe must produce a callable program")
    checked = cast(_AsyncProgram, program)

    async def run(source: Any) -> Any:
        state = Run(accumulate=accumulate)
        try:
            candidate = await checked(source, (), state)
        except _Abort as error:
            return Err(error.issue)
        if not accumulate:
            return Ok(candidate)
        return Invalid(tuple(state.issues)) if state.issues else Valid(candidate)

    return run
