"""Indexed, synchronous BinderP over an explicitly constructed set of public optics.

For a fixed callback X -> Y, the inner arrow varies with each operation.
Specialized built-ins use ST-6's pointwise delegation to shipping FastP.
The four fundamental operations spell out the otherwise erased type indices.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol, cast, overload

from lenspy import (
    Hit,
    Miss,
    PAffineTraversal,
    PLens,
    PPrism,
    PTraversal,
    Segment,
    Update,
    at_index,
    each_list,
    item,
    lens,
    prism,
)
from lenspy._display import callable_name
from lenspy._engine import FastP, _IDENTITY

type Binder[X, Y, S, T] = Callable[[Callable[[X], Y]], Callable[[S], T]]


def focus[X, Y](callback: Callable[[X], Y], /) -> Callable[[X], Y]:
    return callback


class PairRunner[S, T](Protocol):
    def __call__[R](self, pair: tuple[S, R], /) -> tuple[T, R]: ...


class ChoiceRunner[S, T](Protocol):
    def __call__[R](self, choice: Miss[R] | Hit[S], /) -> Miss[R] | Hit[T]: ...


class Identity(Protocol):
    """Only the unboxed Identity specialization of a lawful walk is needed."""

    def pure[V](self, value: V, /) -> V: ...
    def map[V, W](self, fn: Callable[[V], W], value: V, /) -> W: ...
    def lift2[V, W, Z](self, fn: Callable[[V, W], Z], left: V, right: W, /) -> Z: ...


class BinderP[X, Y]:
    __slots__ = ("_delegate",)

    def __init__(self, delegate: FastP):
        self._delegate = delegate

    def dimap[S, T, U, V](
        self,
        before: Callable[[S], U],
        after: Callable[[V], T],
        body: Binder[X, Y, U, V],
    ) -> Binder[X, Y, S, T]:
        def bind(operation: Callable[[X], Y]) -> Callable[[S], T]:
            inner = body(operation)
            return lambda source: after(inner(before(source)))

        return bind

    def first[S, T](
        self, body: Binder[X, Y, S, T]
    ) -> Callable[[Callable[[X], Y]], PairRunner[S, T]]:
        def bind(operation: Callable[[X], Y]) -> PairRunner[S, T]:
            inner = body(operation)

            def run[R](pair: tuple[S, R], /) -> tuple[T, R]:
                return inner(pair[0]), pair[1]

            return run

        return bind

    def right[S, T](
        self, body: Binder[X, Y, S, T]
    ) -> Callable[[Callable[[X], Y]], ChoiceRunner[S, T]]:
        def bind(operation: Callable[[X], Y]) -> ChoiceRunner[S, T]:
            inner = body(operation)

            def run[R](choice: Miss[R] | Hit[S], /) -> Miss[R] | Hit[T]:
                if isinstance(choice, Miss):
                    return choice
                if isinstance(choice, Hit):
                    return Hit(inner(choice.value))
                raise TypeError("a matcher must return Hit(focus) or Miss(target)")

            return run

        return bind

    def wander[S, T, U, V](
        self,
        walk: Callable[[Identity, Callable[[U], V], S], T],
        body: Binder[X, Y, U, V],
    ) -> Binder[X, Y, S, T]:
        def bind(operation: Callable[[X], Y]) -> Callable[[S], T]:
            inner = body(operation)
            return lambda source: walk(_IDENTITY, inner, source)

        return bind

    # Typed entry points to the exact shipping residuals. Lookup/segment are
    # passed through unexamined, just as in the public update recipe.
    def lens[S, T, U, V](
        self,
        get: Callable[[S], U],
        put: Callable[[S, V], T],
        body: Binder[X, Y, U, V],
        *,
        segment: Segment | None = None,
        lookup: Callable[[S], object] | None = None,
    ) -> Binder[X, Y, S, T]:
        delegate = self._delegate
        return lambda operation: delegate.lens(
            get, put, body(operation), segment=segment, lookup=lookup
        )

    def prism[S, T, U, V](
        self,
        match: Callable[[S], Hit[U] | Miss[T]],
        build: Callable[[V], T],
        body: Binder[X, Y, U, V],
        *,
        segment: Segment | None = None,
    ) -> Binder[X, Y, S, T]:
        delegate = self._delegate
        return lambda operation: delegate.prism(
            match, build, body(operation), segment=segment
        )

    def item[K, V](
        self, key: K, body: Binder[X, Y, V, V]
    ) -> Binder[X, Y, dict[K, V], dict[K, V]]:
        # Unselected values are carried over. An arbitrary key update cannot
        # generally turn a homogeneous dict[K, U] into a dict[K, V].
        delegate = self._delegate
        return lambda operation: delegate.item(key, body(operation))

    def each_list[U, V](
        self, body: Binder[X, Y, U, V]
    ) -> Binder[X, Y, list[U], list[V]]:
        delegate = self._delegate
        return lambda operation: delegate.each_list(body(operation))


type Writable[S, T, A, B] = (
    PLens[S, T, A, B]
    | PTraversal[S, T, A, B]
    | PPrism[S, T, A, B]
    | PAffineTraversal[S, T, A, B]
)

_MINT = object()


@dataclass(frozen=True, slots=True, init=False, eq=False)
class Trusted[S, T, A, B]:
    """A construction witness; arbitrary user-supplied recipes have no import path."""

    optic: Writable[S, T, A, B]

    def __init__(self, token: object, optic: Writable[S, T, A, B]):
        if token is not _MINT:
            raise TypeError("use the trusted public-optic factories")
        object.__setattr__(self, "optic", optic)

    def __rshift__[C, D](self, inner: Trusted[A, B, C, D]) -> Trusted[S, T, C, D]:
        if type(inner) is not Trusted:
            raise TypeError("composition requires a trusted construction witness")
        return Trusted(_MINT, self.optic.then(inner.optic))


def trusted_item[K, A](
    key: K, value: type[A], /
) -> Trusted[dict[K, A], dict[K, A], A, A]:
    return Trusted(_MINT, item(key, value))


def trusted_at_index[A](
    index: int, value: type[A], /
) -> Trusted[list[A], list[A], A, A]:
    return Trusted(_MINT, at_index(index, value))


@overload
def trusted_each_list[A](source: type[A], /) -> Trusted[list[A], list[A], A, A]: ...


@overload
def trusted_each_list[A, B](
    source: type[A], target: type[B], /
) -> Trusted[list[A], list[B], A, B]: ...


def trusted_each_list[A, B](
    source: type[A], target: type[B] | None = None, /
) -> Trusted[list[A], list[A], A, A] | Trusted[list[A], list[B], A, B]:
    if target is None:
        return Trusted(_MINT, each_list(source))
    return Trusted(_MINT, each_list(source, target))


def trusted_lens[S, T, A, B](
    get: Callable[[S], A], put: Callable[[S, B], T], /, *, name: str
) -> Trusted[S, T, A, B]:
    return Trusted(_MINT, lens(get, put, name=name))


def trusted_prism[S, T, A, B](
    match: Callable[[S], Hit[A] | Miss[T]], build: Callable[[B], T], /, *, name: str
) -> Trusted[S, T, A, B]:
    return Trusted(_MINT, prism(match, build, name=name))


@dataclass(frozen=True, slots=True)
class Prepared[S, T, A, B]:
    runner: Binder[A, B, S, T]
    description: str

    def bind(self, operation: Callable[[A], B], /) -> Update[S, T]:
        return Update(
            self.runner(operation),
            f"{self.description}, modify={callable_name(operation)}",
            "fast",
        )


def prepare_binder[S, T, A, B](trusted: Trusted[S, T, A, B], /) -> Prepared[S, T, A, B]:
    if type(trusted) is not Trusted:
        raise TypeError("preparation requires a trusted construction witness")
    optic = trusted.optic
    algebra = BinderP[A, B](FastP())
    # The public Recipe boundary is erased. Construction witnesses retain the
    # four public optic indices; only library factories/composition reach here.
    binder = cast(Binder[A, B, S, T], optic._recipe(algebra, focus))
    return Prepared(binder, optic._render_description())
