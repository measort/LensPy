"""Prepared ordinary callables with persistent descriptions."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ._display import callable_name
from ._engine import Backend


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Read[S, A]:
    _run: Callable[[S], A] = field(repr=False)
    _description: str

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
        return f"Update({self._description}, backend={self.backend!r})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class CheckedUpdate[S, R]:
    """A prepared Result or accumulating validation operation."""

    _run: Callable[[S], R]
    _description: str

    def __call__(self, source: S, /) -> R:
        return self._run(source)

    def compile(self) -> CheckedUpdate[S, R]:
        return self

    def __repr__(self) -> str:
        return f"CheckedUpdate({self._description})"
