"""Sequential async interpretations, separate from synchronous fast paths.

Known operations await each focus directly. An opaque synchronous ``wander``
first records a finite, source-specific Applicative tape, then interprets it
in construction order. Recording may enumerate source values, but never calls
the focus callback or creates its awaitable. A tape is execution-local and
linear to evaluate, including left-associated walks and shared effect values.

Custom walks must be pure apart from their declared Applicative operations.
Their synchronous enumeration cannot suspend or acquire async resources. The
callback owns its resources, and cancellation propagates through its await.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Literal, Protocol, cast

from ._engine import (
    Action,
    Backend,
    FunctionP,
    Put,
    Recipe,
    Walk,
    _IDENTITY,  # pyright: ignore[reportPrivateUsage]
    plain_dict,
    plain_list,
)
from .results import Hit, Miss, Segment

type AsyncAction = Callable[[Any], Awaitable[Any]]
type _Instruction = tuple[Literal["pure", "effect", "map", "lift2"], Any, Any, Any]


class _Rebuild(Protocol):
    def map(self, fn: Action, value: Any) -> Any: ...

    def lift2(self, fn: Put, left: Any, right: Any) -> Any: ...


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class _Deferred:
    app: _AsyncApp
    index: int

    def __repr__(self) -> str:
        return f"DeferredAsyncValue(index={self.index})"


class _AsyncApp:
    """Record Python's operation order without creating coroutine objects."""

    __slots__ = ("_steps",)

    def __init__(self) -> None:
        self._steps: list[_Instruction] = []

    def _add(self, instruction: _Instruction) -> _Deferred:
        index = len(self._steps)
        self._steps.append(instruction)
        return _Deferred(self, index)

    def _index(self, value: _Deferred) -> int:
        if type(value) is not _Deferred or value.app is not self:
            raise TypeError("a walk must use values from its current Applicative")
        return value.index

    def pure(self, value: Any) -> _Deferred:
        return self._add(("pure", value, None, None))

    def effect(self, action: AsyncAction, value: Any) -> _Deferred:
        return self._add(("effect", action, value, None))

    def map(self, fn: Action, value: _Deferred) -> _Deferred:
        return self._add(("map", fn, self._index(value), None))

    def lift2(self, fn: Put, left: _Deferred, right: _Deferred) -> _Deferred:
        return self._add(("lift2", fn, self._index(left), self._index(right)))

    async def run(self, output: _Deferred, rebuild: _Rebuild = _IDENTITY) -> Any:
        index = self._index(output)
        map_value, lift2_values = rebuild.map, rebuild.lift2
        values: list[Any] = []
        for kind, operation, left, right in self._steps:
            if kind == "pure":
                values.append(operation)
            elif kind == "effect":
                values.append(await operation(left))
            elif kind == "map":
                values.append(map_value(operation, values[left]))
            else:
                values.append(lift2_values(operation, values[left], values[right]))
        return values[index]

    def __repr__(self) -> str:
        return f"SequentialAsyncApplicative(steps={len(self._steps)})"


class AsyncFunctionP(FunctionP):
    """Reference update interpretation in sequential async functions."""

    __slots__ = ()

    def dimap(
        self, before: Action, after: Action, body: AsyncAction
    ) -> AsyncAction:
        async def run(source: Any) -> Any:
            return after(await body(before(source)))

        return run

    def first(self, body: AsyncAction) -> AsyncAction:
        async def run(pair: Any) -> tuple[Any, Any]:
            return await body(pair[0]), pair[1]

        return run

    def right(self, body: AsyncAction) -> AsyncAction:
        async def run(choice: Any) -> Any:
            if isinstance(choice, Miss):
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                return Hit(await body(cast("Hit[object]", choice).value))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: AsyncAction) -> AsyncAction:
        async def run(source: Any) -> Any:
            app = _AsyncApp()

            def effect(value: Any) -> _Deferred:
                return app.effect(body, value)

            output = walk(app, effect, source)
            return await app.run(output)

        return run


class AsyncFastP(AsyncFunctionP):
    """Await known operations directly, without a per-execution tape."""

    __slots__ = ()

    def lens(
        self,
        get: Action,
        put: Put,
        body: AsyncAction,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> AsyncAction:
        async def run(source: Any) -> Any:
            return put(source, await body(get(source)))

        return run

    def prism(
        self,
        match: Action,
        build: Action,
        body: AsyncAction,
        *,
        segment: Segment | None = None,
    ) -> AsyncAction:
        async def run(source: Any) -> Any:
            result = match(source)
            if isinstance(result, Miss):
                return cast("Miss[object]", result).value
            if isinstance(result, Hit):
                return build(await body(cast("Hit[object]", result).value))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def affine(
        self,
        match: Action,
        put: Put,
        body: AsyncAction,
        *,
        segment: Segment | None = None,
    ) -> AsyncAction:
        async def run(source: Any) -> Any:
            result = match(source)
            if isinstance(result, Miss):
                return cast("Miss[object]", result).value
            if isinstance(result, Hit):
                return put(source, await body(cast("Hit[object]", result).value))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def item(self, key: Any, body: AsyncAction) -> AsyncAction:
        async def run(source: Any) -> dict[Any, Any]:
            original = plain_dict(source)
            replacement = await body(original[key])
            result = original.copy()
            result[key] = replacement
            return result

        return run

    def each_list(self, body: AsyncAction) -> AsyncAction:
        async def run(source: Any) -> list[Any]:
            original = plain_list(source)
            if not original:
                return original
            result: list[Any] = []
            for value in original:
                result.append(await body(value))
            return result

        return run


def prepare_async(
    recipe: Recipe,
    action: AsyncAction,
    backend: Backend = "fast",
) -> AsyncAction:
    """Prepare a reusable async program without evaluating its callback."""
    if backend == "fast":
        interpreter: AsyncFunctionP = AsyncFastP()
    elif backend == "reference":
        interpreter = AsyncFunctionP()
    else:
        raise ValueError(f"unknown update backend: {backend!r}")
    program = recipe(interpreter, action)
    if not callable(program):
        raise TypeError("an optic recipe must produce a callable program")
    return cast(AsyncAction, program)
