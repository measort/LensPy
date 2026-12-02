"""Prepared ordinary callables with bounded, passive descriptions.

Construction bounds owned text, so repeated ``then`` calls never copy an
unbounded prefix. Execution remains ordinary nested sequential calls; this
display bound does not make arbitrarily deep execution chains stack safe.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field

from ._display import callable_name, operation_description, safe_repr
from ._engine import Backend


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Read[S, A]:
    _run: Callable[[S], A] = field(repr=False)
    _description: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "_description", operation_description(self._description))

    def __call__(self, source: S, /) -> A:
        return self._run(source)

    def then[B](self, operation: Callable[[A], B], /) -> Read[S, B]:
        run = self._run

        def chained(source: S) -> B:
            return operation(run(source))

        return Read(chained, f"{self._description} >> {callable_name(operation)}")

    def compile(self) -> Read[S, A]:
        """Already prepared; preserve the described callable object."""
        return self

    def __repr__(self) -> str:
        return f"Read({self._description})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Update[S, T]:
    _run: Callable[[S], T] = field(repr=False)
    _description: str
    backend: Backend = "fast"

    def __post_init__(self) -> None:
        object.__setattr__(self, "_description", operation_description(self._description))

    def __call__(self, source: S, /) -> T:
        return self._run(source)

    def then[U](self, operation: Callable[[T], U], /) -> Update[S, U]:
        """Sequential composition; never reorder callbacks or coalesce writes."""
        run = self._run

        def chained(source: S) -> U:
            return operation(run(source))

        return Update(
            chained,
            f"{self._description} >> {callable_name(operation)}",
            self.backend,
        )

    def compile(self) -> Update[S, T]:
        """Already prepared; preserve the described callable object."""
        return self

    def __repr__(self) -> str:
        return f"Update({self._description}, backend={safe_repr(self.backend)})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class AsyncUpdate[S, T]:
    """A reusable sequential update; each call creates a fresh coroutine."""

    _run: Callable[[S], Awaitable[T]] = field(repr=False)
    _description: str
    backend: Backend = "fast"

    def __post_init__(self) -> None:
        object.__setattr__(self, "_description", operation_description(self._description))

    async def __call__(self, source: S, /) -> T:
        return await self._run(source)

    def then[U](self, operation: Callable[[T], U], /) -> AsyncUpdate[S, U]:
        """Apply a synchronous operation after this update completes."""
        run = self._run

        async def chained(source: S) -> U:
            return operation(await run(source))

        return AsyncUpdate(
            chained,
            f"{self._description} >> {callable_name(operation)}",
            self.backend,
        )

    def then_async[U](
        self, operation: Callable[[T], Awaitable[U]], /
    ) -> AsyncUpdate[S, U]:
        """Await another operation after this update completes."""
        run = self._run

        async def chained(source: S) -> U:
            return await operation(await run(source))

        return AsyncUpdate(
            chained,
            f"{self._description} >> await {callable_name(operation)}",
            self.backend,
        )

    def compile(self) -> AsyncUpdate[S, T]:
        return self

    def __repr__(self) -> str:
        return f"AsyncUpdate({self._description}, backend={safe_repr(self.backend)})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class CheckedUpdate[S, R]:
    """A prepared Result or accumulating validation operation."""

    _run: Callable[[S], R]
    _description: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "_description", operation_description(self._description))

    def __call__(self, source: S, /) -> R:
        return self._run(source)

    def compile(self) -> CheckedUpdate[S, R]:
        return self

    def __repr__(self) -> str:
        return f"CheckedUpdate({self._description})"
