"""Typed optics over a small, explicitly erased profunctor interpretation.

The public four-parameter contracts preserve source/target/focus relationships.
Any is confined to recipe interpretation, visitor callbacks and the runtime
composition dispatcher; it does not replace the public composition overloads.
"""

from __future__ import annotations

# The composition dispatcher owns the private state of all optic kinds here.
# pyright: reportPrivateUsage=false
from collections.abc import Awaitable, Callable, Hashable, Iterable
from dataclasses import dataclass
from dataclasses import field as data_field
from typing import TYPE_CHECKING, Any, ClassVar, Generic, TypeVar, cast, overload

from . import _engine
from ._async import prepare_async
from ._checked import prepare_async_checked, prepare_checked
from ._display import (
    Description,
    callable_name,
    passive_default_prefix as _passive_default_prefix,
    safe_repr,
    type_name,
)
from ._engine import Backend, Recipe, Visit, Visitor
from ._patches import (
    AsyncEdit,
    Edit,
    Slot,
    SlotPlan,
    flatten_slots,
    replace_indices,
    replace_items,
)
from .operations import AsyncUpdate, CheckedUpdate, Read, Update
from .results import (
    MISSING,
    Found,
    Hit,
    Miss,
    NoFocusError,
    Preview,
    Result,
    Segment,
    Validated,
)

if TYPE_CHECKING:
    from .fields import Field


# Explicit invariance avoids order-sensitive automatic variance inference
# across the mutually recursive optic/bound/field type graph. Generic methods
# and factories retain PEP 695 syntax and their precise public relationships.
S = TypeVar("S")
T = TypeVar("T")
A = TypeVar("A")
B = TypeVar("B")


def _preview[A](visit: Visit, source: object) -> Preview[A]:
    present, value = _engine.preview(visit, source)
    return Found(cast(A, value)) if present else MISSING


def _one(visit: Visit, source: object, description: Description) -> Any:
    present, value = _engine.preview(visit, source)
    if not present:
        raise NoFocusError(f"Lens produced no focus: {description.render()}")
    return value


def _map_visit[A, C](visit: Visit, fn: Callable[[A], C]) -> Visit:
    def selected(source: Any, emit: Visitor) -> bool:
        def mapped(value: Any) -> bool:
            return emit(fn(value))

        return visit(source, mapped)

    return selected


class _ModifyDisplayCache:
    # Keep the optional derived value out of the positional dataclass pickle
    # state, including the subsequent match/build fields of PPrism.
    __slots__ = ("_modify_display",)
    _modify_display: str


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class _Writable(_ModifyDisplayCache, Generic[S, T, A, B]):
    _recipe: Recipe = data_field(repr=False)
    _description: Description
    _visit: Visit | None = data_field(default=None, init=False, repr=False)
    _slot_plan: SlotPlan | None = data_field(default=None, kw_only=True, repr=False)
    _kind: ClassVar[str] = "Optic"

    def _visitor(self) -> Visit:
        visit = self._visit
        if visit is None:
            visit = _engine.prepare_visit(self._recipe)
            # Cache only a source-free program. Duplicate concurrent preparation
            # is harmless for lawful, pure recipe constructors.
            object.__setattr__(self, "_visit", visit)
        return visit

    def _display_for_modify(self) -> str:
        description = self._description
        if type(description) is not Description or description.label is not None:
            return description.render()
        cls = type(self)
        if (
            cls is not PLens
            and cls is not PTraversal
            and cls is not PPrism
            and cls is not PAffineTraversal
        ):
            return description.render()
        display: str | None = getattr(self, "_modify_display", None)
        if display is None:
            display = description.render()
            if _passive_default_prefix(description):
                object.__setattr__(self, "_modify_display", display)
        return display

    def modify(
        self,
        operation: Callable[[A], B],
        /,
        *,
        backend: Backend = "fast",
    ) -> Update[S, T]:
        run = _engine.prepare_update(self._recipe, operation, backend)
        return Update(
            cast(Callable[[S], T], run),
            f"{self._display_for_modify()}, modify={callable_name(operation)}",
            backend,
        )

    def set(self, value: B, /, *, backend: Backend = "fast") -> Update[S, T]:
        def replacement(_: A) -> B:
            return value

        run = _engine.prepare_update(self._recipe, replacement, backend)
        return Update(
            cast(Callable[[S], T], run),
            f"{self._description.render()}, set={safe_repr(value)}",
            backend,
        )

    def modify_async(
        self,
        operation: Callable[[A], Awaitable[B]],
        /,
        *,
        backend: Backend = "fast",
    ) -> AsyncUpdate[S, T]:
        """Prepare sequential awaiting; source access starts when awaited."""
        run = prepare_async(self._recipe, operation, backend)
        return AsyncUpdate(
            cast(Callable[[S], Awaitable[T]], run),
            f"{self._description.render()}, modify_async={callable_name(operation)}",
            backend,
        )

    def modify_result(
        self,
        operation: Callable[[A], Result[B]],
        /,
        *,
        require_match: bool = False,
    ) -> CheckedUpdate[S, Result[T]]:
        """Lift a Result-producing callback and stop at the first issue."""
        run = prepare_checked(
            self._recipe, operation, accumulate=False, require_match=require_match
        )
        return CheckedUpdate(
            cast(Callable[[S], Result[T]], run),
            f"{self._description.render()}, modify_result={callable_name(operation)}, "
            f"require_match={safe_repr(require_match)}",
        )

    def modify_validated(
        self,
        operation: Callable[[A], Validated[B]],
        /,
        *,
        require_match: bool = False,
    ) -> CheckedUpdate[S, Validated[T]]:
        """Lift a validation callback and accumulate independent issues."""
        run = prepare_checked(
            self._recipe, operation, accumulate=True, require_match=require_match
        )
        return CheckedUpdate(
            cast(Callable[[S], Validated[T]], run),
            f"{self._description.render()}, modify_validated={callable_name(operation)}, "
            f"require_match={safe_repr(require_match)}",
        )

    def modify_result_async(
        self,
        operation: Callable[[A], Awaitable[Result[B]]],
        /,
        *,
        require_match: bool = False,
    ) -> AsyncUpdate[S, Result[T]]:
        """Await focus results in order and stop at the first issue."""
        run = prepare_async_checked(
            self._recipe, operation, accumulate=False, require_match=require_match
        )
        return AsyncUpdate(
            cast(Callable[[S], Awaitable[Result[T]]], run),
            f"{self._description.render()}, modify_result_async={callable_name(operation)}, "
            f"require_match={safe_repr(require_match)}",
        )

    def modify_validated_async(
        self,
        operation: Callable[[A], Awaitable[Validated[B]]],
        /,
        *,
        require_match: bool = False,
    ) -> AsyncUpdate[S, Validated[T]]:
        """Await independent validations in order and accumulate their issues."""
        run = prepare_async_checked(
            self._recipe, operation, accumulate=True, require_match=require_match
        )
        return AsyncUpdate(
            cast(Callable[[S], Awaitable[Validated[T]]], run),
            f"{self._description.render()}, modify_validated_async={callable_name(operation)}, "
            f"require_match={safe_repr(require_match)}",
        )

    def collect(self, source: S, /) -> list[A]:
        return cast(list[A], _engine.collect(self._visitor(), source))

    def collector(self) -> Read[S, list[A]]:
        visit = self._visitor()

        def read(source: S) -> list[A]:
            return cast(list[A], _engine.collect(visit, source))

        return Read(read, f"collect({self._description.render()})")

    def preview(self, source: S, /) -> Preview[A]:
        return _preview(self._visitor(), source)

    def previewer(self) -> Read[S, Preview[A]]:
        visit = self._visitor()

        def read(source: S) -> Preview[A]:
            return _preview(visit, source)

        return Read(read, f"preview({self._description.render()})")

    def select[C](self, fn: Callable[[A], C], /) -> Fold[S, C]:
        return Fold(
            _map_visit(self._visitor(), fn),
            self._description.then(Description(f"select({callable_name(fn)})")),
        )

    def bind(self, source: S, /) -> Bound[S, T, A, B]:
        return Bound(self, source)

    def __repr__(self) -> str:
        return f"{self._kind}({self._description.render()})"


class PLens(_Writable[S, T, A, B]):
    __slots__ = ()
    _kind = "Lens"

    def view(self, source: S, /) -> A:
        return cast(A, _one(self._visitor(), source, self._description))

    def reader(self) -> Read[S, A]:
        visit, description = self._visitor(), self._description

        def read(source: S) -> A:
            return cast(A, _one(visit, source, description))

        return Read(read, f"view({description.render()})")

    def select[C](self, fn: Callable[[A], C], /) -> Getter[S, C]:
        return Getter(
            _map_visit(self._visitor(), fn),
            self._description.then(Description(f"select({callable_name(fn)})")),
        )

    def field[C](self: PLens[S, T, A, A], token: Field[A, C], /) -> PLens[S, T, C, C]:
        return self.then(token.optic())

    def bind(self, source: S, /) -> BoundLens[S, T, A, B]:
        return BoundLens(self, source)

    @overload
    def then[C, D](self, inner: PLens[A, B, C, D], /) -> PLens[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PPrism[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PAffineTraversal[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PTraversal[A, B, C, D], /
    ) -> PTraversal[S, T, C, D]: ...

    def then[C, D](self, inner: _Writable[A, B, C, D], /) -> _Writable[S, T, C, D]:
        return _compose(self, inner)

    __rshift__ = then


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class PPrism(_Writable[S, T, A, B]):
    _match: Callable[[S], Hit[A] | Miss[T]] = data_field(repr=False)
    _build: Callable[[B], T] = data_field(repr=False)
    _kind: ClassVar[str] = "Prism"

    def match(self, source: S, /) -> Hit[A] | Miss[T]:
        return self._match(source)

    def review(self, value: B, /) -> T:
        return self._build(value)

    @overload
    def then[C, D](
        self, inner: PLens[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](self, inner: PPrism[A, B, C, D], /) -> PPrism[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PAffineTraversal[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PTraversal[A, B, C, D], /
    ) -> PTraversal[S, T, C, D]: ...

    def then[C, D](self, inner: _Writable[A, B, C, D], /) -> _Writable[S, T, C, D]:
        return _compose(self, inner)

    __rshift__ = then


class PAffineTraversal(_Writable[S, T, A, B]):
    __slots__ = ()
    _kind = "AffineTraversal"

    @overload
    def then[C, D](
        self, inner: PLens[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PPrism[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PAffineTraversal[A, B, C, D], /
    ) -> PAffineTraversal[S, T, C, D]: ...

    @overload
    def then[C, D](
        self, inner: PTraversal[A, B, C, D], /
    ) -> PTraversal[S, T, C, D]: ...

    def then[C, D](self, inner: _Writable[A, B, C, D], /) -> _Writable[S, T, C, D]:
        return _compose(self, inner)

    __rshift__ = then


class PTraversal(_Writable[S, T, A, B]):
    __slots__ = ()
    _kind = "Traversal"

    def then[C, D](self, inner: _Writable[A, B, C, D], /) -> PTraversal[S, T, C, D]:
        return cast(PTraversal[S, T, C, D], _compose(self, inner))

    __rshift__ = then


type Lens[S, A] = PLens[S, S, A, A]
type Prism[S, A] = PPrism[S, S, A, A]
type AffineTraversal[S, A] = PAffineTraversal[S, S, A, A]
type Traversal[S, A] = PTraversal[S, S, A, A]


def _edit_slots[S, A](optic: Lens[S, A]) -> tuple[Slot, ...]:
    if not isinstance(optic, PLens) or optic._slot_plan is None:  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError("patch edits require item, at_index, or an adapter field")
    return flatten_slots(optic._slot_plan)


def _edit[S, A](
    optic: Lens[S, A], apply: Callable[[A], A], description: str
) -> Edit[S]:
    return Edit(
        _edit_slots(optic),
        apply,
        f"{optic._description.render()}, {description}",
    )


def edit[S, A](optic: Lens[S, A], value: A, /) -> Edit[S]:
    """Prepare a replacement for an addressable, monomorphic lens."""
    return _edit(optic, lambda _: value, f"set={safe_repr(value)}")


def edit_with[S, A](optic: Lens[S, A], operation: Callable[[A], A], /) -> Edit[S]:
    """Prepare a callback that will observe the original focus."""
    return _edit(optic, operation, f"modify={callable_name(operation)}")


def edit_with_async[S, A](
    optic: Lens[S, A], operation: Callable[[A], Awaitable[A]], /
) -> AsyncEdit[S]:
    """Prepare an explicitly awaited callback on an original Patch focus."""
    return AsyncEdit(
        _edit_slots(optic),
        operation,
        f"{optic._description.render()}, modify_async={callable_name(operation)}",
    )


def _compose[S, T, A, B, C, D](
    outer: _Writable[S, T, A, B],
    inner: _Writable[A, B, C, D],
) -> _Writable[S, T, C, D]:
    if not isinstance(inner, _Writable):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError("Optic composition requires a writable optic")

    def recipe(p: Any, body: Any) -> Any:
        return outer._recipe(p, inner._recipe(p, body))

    description = outer._description.then(inner._description)
    if isinstance(outer, PTraversal) or isinstance(inner, PTraversal):
        return PTraversal(recipe, description)
    if isinstance(outer, PLens) and isinstance(inner, PLens):
        outer_plan, inner_plan = outer._slot_plan, inner._slot_plan
        plan = (
            (outer_plan, inner_plan)
            if outer_plan is not None and inner_plan is not None
            else None
        )
        return PLens(recipe, description, _slot_plan=plan)
    if isinstance(outer, PPrism) and isinstance(inner, PPrism):
        # Runtime kind refinement erases parameters. The overload contracts
        # above establish A/B alignment before this small boundary.
        def match(source: S) -> Hit[C] | Miss[T]:
            first = outer.match(source)
            if isinstance(first, Miss):
                return first
            second = inner.match(first.value)
            if isinstance(second, Miss):
                return Miss(outer.review(second.value))
            return second

        def build(value: D) -> T:
            return cast(T, outer.review(inner.review(value)))  # pyright: ignore[reportUnnecessaryCast]

        return PPrism(recipe, description, match, build)
    return PAffineTraversal(recipe, description)


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Bound(Generic[S, T, A, B]):
    _optic: _Writable[S, T, A, B] = data_field(repr=False)
    _source: S = data_field(repr=False)

    def collect(self) -> list[A]:
        return self._optic.collect(self._source)

    def preview(self) -> Preview[A]:
        return self._optic.preview(self._source)

    def set(self, value: B, /, *, backend: Backend = "fast") -> T:
        return self._optic.set(value, backend=backend)(self._source)

    def modify(self, fn: Callable[[A], B], /, *, backend: Backend = "fast") -> T:
        return self._optic.modify(fn, backend=backend)(self._source)

    async def modify_async(
        self,
        fn: Callable[[A], Awaitable[B]],
        /,
        *,
        backend: Backend = "fast",
    ) -> T:
        return await self._optic.modify_async(fn, backend=backend)(self._source)

    async def modify_result_async(
        self,
        fn: Callable[[A], Awaitable[Result[B]]],
        /,
        *,
        require_match: bool = False,
    ) -> Result[T]:
        return await self._optic.modify_result_async(
            fn, require_match=require_match
        )(self._source)

    async def modify_validated_async(
        self,
        fn: Callable[[A], Awaitable[Validated[B]]],
        /,
        *,
        require_match: bool = False,
    ) -> Validated[T]:
        return await self._optic.modify_validated_async(
            fn, require_match=require_match
        )(self._source)

    def __repr__(self) -> str:
        return f"Bound({self._optic!r}, source={safe_repr(self._source)})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class BoundLens(Bound[S, T, A, B]):
    _optic: PLens[S, T, A, B] = data_field(repr=False)

    def view(self) -> A:
        return self._optic.view(self._source)

    def __repr__(self) -> str:
        return f"BoundLens({self._optic!r}, source={safe_repr(self._source)})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Fold(Generic[S, A]):
    """A read-only visit program. Iterators remain borrowed and one-shot."""

    _visit: Visit = data_field(repr=False)
    _description: Description

    def collect(self, source: S, /) -> list[A]:
        return cast(list[A], _engine.collect(self._visit, source))

    def collector(self) -> Read[S, list[A]]:
        def read(source: S) -> list[A]:
            return self.collect(source)

        return Read(read, f"collect({self._description.render()})")

    def preview(self, source: S, /) -> Preview[A]:
        return _preview(self._visit, source)

    def previewer(self) -> Read[S, Preview[A]]:
        def read(source: S) -> Preview[A]:
            return self.preview(source)

        return Read(read, f"preview({self._description.render()})")

    def select[C](self, fn: Callable[[A], C], /) -> Fold[S, C]:
        return Fold(
            _map_visit(self._visit, fn),
            self._description.then(Description(f"select({callable_name(fn)})")),
        )

    def then[C](self, inner: Fold[A, C], /) -> Fold[S, C]:
        def visit(source: Any, emit: Visitor) -> bool:
            def nested(value: Any) -> bool:
                return inner._visit(value, emit)

            return self._visit(source, nested)

        return Fold(visit, self._description.then(inner._description))

    __rshift__ = then

    def bind(self, source: S, /) -> BoundFold[S, A]:
        return BoundFold(self, source)

    def __repr__(self) -> str:
        return f"Fold({self._description.render()})"


class Getter(Fold[S, A]):
    __slots__ = ()

    def view(self, source: S, /) -> A:
        return cast(A, _one(self._visit, source, self._description))

    def as_callable(self) -> Read[S, A]:
        visit, description = self._visit, self._description

        def read(source: S) -> A:
            return cast(A, _one(visit, source, description))

        return Read(read, f"view({description.render()})")

    reader = as_callable

    def select[C](self, fn: Callable[[A], C], /) -> Getter[S, C]:
        return Getter(
            _map_visit(self._visit, fn),
            self._description.then(Description(f"select({callable_name(fn)})")),
        )

    @overload
    def then[C](self, inner: Getter[A, C], /) -> Getter[S, C]: ...

    @overload
    def then[C](self, inner: Fold[A, C], /) -> Fold[S, C]: ...

    def then[C](self, inner: Fold[A, C], /) -> Fold[S, C]:
        def visit(source: Any, emit: Visitor) -> bool:
            def nested(value: Any) -> bool:
                return inner._visit(value, emit)

            return self._visit(source, nested)

        description = self._description.then(inner._description)
        if isinstance(inner, Getter):
            return Getter(visit, description)
        return Fold(visit, description)

    __rshift__ = then

    def bind(self, source: S, /) -> BoundGetter[S, A]:
        return BoundGetter(self, source)

    def __repr__(self) -> str:
        return f"Getter({self._description.render()})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class BoundFold(Generic[S, A]):
    _optic: Fold[S, A] = data_field(repr=False)
    _source: S = data_field(repr=False)

    def collect(self) -> list[A]:
        return self._optic.collect(self._source)

    def preview(self) -> Preview[A]:
        return self._optic.preview(self._source)

    def __repr__(self) -> str:
        return f"BoundFold({self._optic!r}, source={safe_repr(self._source)})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class BoundGetter(BoundFold[S, A]):
    _optic: Getter[S, A] = data_field(repr=False)

    def view(self) -> A:
        return self._optic.view(self._source)

    def __repr__(self) -> str:
        return f"BoundGetter({self._optic!r}, source={safe_repr(self._source)})"


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Root(Generic[S]):
    _model: type[S] = data_field(repr=False)

    def field[A](self, token: Field[S, A], /) -> Lens[S, A]:
        return token.optic()

    def select[A](self, fn: Callable[[S], A], /) -> Getter[S, A]:
        return getter(fn, name=f"{type_name(self._model)}.select({callable_name(fn)})")

    def __repr__(self) -> str:
        return f"Root({type_name(self._model)})"


def root[S](model: type[S], /) -> Root[S]:
    return Root(model)


def lens[S, T, A, B](
    get: Callable[[S], A],
    put: Callable[[S, B], T],
    /,
    *,
    name: str,
) -> PLens[S, T, A, B]:
    return _lens(get, put, name, Segment("optic", name))


def _lens[S, T, A, B](
    get: Callable[[S], A],
    put: Callable[[S, B], T],
    name: str,
    segment: Segment,
    slot: Slot | None = None,
) -> PLens[S, T, A, B]:
    lookup = slot.lookup if slot is not None else None

    def recipe(p: Any, body: Any) -> Any:
        return p.lens(get, put, body, segment=segment, lookup=lookup)

    return PLens(recipe, Description(name), _slot_plan=slot)


def prism[S, T, A, B](
    match: Callable[[S], Hit[A] | Miss[T]],
    build: Callable[[B], T],
    /,
    *,
    name: str,
) -> PPrism[S, T, A, B]:
    segment = Segment("optic", name)

    def recipe(p: Any, body: Any) -> Any:
        return p.prism(match, build, body, segment=segment)

    return PPrism(recipe, Description(name), match, build)


def affine[S, T, A, B](
    match: Callable[[S], Hit[A] | Miss[T]],
    put: Callable[[S, B], T],
    /,
    *,
    name: str,
) -> PAffineTraversal[S, T, A, B]:
    segment = Segment("optic", name)

    def recipe(p: Any, body: Any) -> Any:
        return p.affine(match, put, body, segment=segment)

    return PAffineTraversal(recipe, Description(name))


def item[K, A](key: K, value_type: type[A], /) -> Lens[dict[K, A], A]:
    """An existing key in an exact dict; value_type is a static type witness."""

    def recipe(p: Any, body: Any) -> Any:
        return p.item(key, body)

    slot = Slot(
        Segment("key", cast(Hashable, key)),
        lambda source: _engine.lookup_item(source, key),
        replace_items,
    )
    return PLens(recipe, Description(f"item({safe_repr(key)})"), _slot_plan=slot)


def at_index[A](index: int, value_type: type[A], /) -> Lens[list[A], A]:
    """An existing non-negative index in an exact list."""
    if type(index) is not int:
        raise TypeError("at_index() requires an int index")
    if index < 0:
        raise ValueError("at_index() requires a non-negative index")

    def get(source: list[A]) -> A:
        return cast(A, _engine.plain_list(source, "at_index")[index])

    def put(source: list[A], value: A) -> list[A]:
        candidate = _engine.plain_list(source, "at_index").copy()
        candidate[index] = value
        return cast(list[A], candidate)

    slot = Slot(
        Segment("index", index),
        lambda source: _engine.lookup_index(source, index),
        replace_indices,
    )
    return _lens(get, put, f"at_index({index})", slot.segment, slot)


@overload
def each_list[A](source_type: type[A], /) -> Traversal[list[A], A]: ...


@overload
def each_list[A, B](
    source_type: type[A],
    target_type: type[B],
    /,
) -> PTraversal[list[A], list[B], A, B]: ...


def each_list(
    source_type: type[Any],
    target_type: type[Any] | None = None,
    /,
) -> PTraversal[Any, Any, Any, Any]:
    """Finite exact-list traversal; optional target witness permits type change."""

    def recipe(p: Any, body: Any) -> Any:
        return p.each_list(body)

    return PTraversal(recipe, Description("each_list()"))


def getter[S, A](get: Callable[[S], A], /, *, name: str) -> Getter[S, A]:
    def visit(source: Any, emit: Visitor) -> bool:
        return emit(get(source))

    return Getter(visit, Description(name))


def folded[S, A](folder: Callable[[S], Iterable[A]], /, *, name: str) -> Fold[S, A]:
    """Read a borrowed iterable; preview consumes only through the first focus."""

    def visit(source: Any, emit: Visitor) -> bool:
        for value in folder(source):
            if not emit(value):
                return False
        return True

    return Fold(visit, Description(name))


def custom_lens[S, T, A, B](recipe: Recipe, /, *, name: str) -> PLens[S, T, A, B]:  # pyright: ignore[reportInvalidTypeVarUse]
    """Advanced erased boundary: the author promises Lens cardinality/laws."""
    return PLens(recipe, Description(name))


def custom_affine[S, T, A, B](
    recipe: Recipe,
    /,
    *,
    name: str,
) -> PAffineTraversal[S, T, A, B]:  # pyright: ignore[reportInvalidTypeVarUse]
    """Advanced erased boundary: the author promises at most one focus."""
    return PAffineTraversal(recipe, Description(name))


def custom_traversal[S, T, A, B](
    recipe: Recipe,
    /,
    *,
    name: str,
) -> PTraversal[S, T, A, B]:  # pyright: ignore[reportInvalidTypeVarUse]
    """Advanced erased boundary: pure recipe, ordered lawful walk required."""
    return PTraversal(recipe, Description(name))
