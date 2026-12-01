"""Internal, staged profunctor interpretations.

``Any`` is deliberate at this higher-kinded boundary. Public optics constrain
the source, target, and focus types before handing a recipe to these engines.
A recipe selects algebra operations during preparation; its residual callable
is reused for data processing. An opaque ``wander`` may still make Applicative
dictionary calls while it executes.

The read interpretation is a visitor rather than a list monoid. Collecting
therefore appends each focus once, and known traversals can stop without
evaluating later foci. Custom walks must propagate unknown exceptions: the
generic read fallback uses a private exception to request early termination.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any, Literal, Protocol, cast

from .results import Hit, Miss, Segment

type Action = Callable[[Any], Any]
type Visitor = Callable[[Any], bool]
type Visit = Callable[[Any, Visitor], bool]
type Walk = Callable[[Any, Action, Any], Any]
type Recipe = Callable[[Any, Any], Any]
type Backend = Literal["fast", "reference"]
type Put = Callable[[Any, Any], Any]


ABSENT = object()


class Applicative[V](Protocol):
    """The common value algebra at the erased walk boundary.

    V may be a direct value, a checked value, or a deferred instruction.
    This is a static contract; no runtime protocol checks are needed.
    """

    def pure(self, value: Any) -> V: ...

    def map(self, fn: Action, value: V) -> V: ...

    def lift2(self, fn: Put, left: V, right: V) -> V: ...


class _IdentityApp:
    """Identity represented directly by the carried Python value."""

    __slots__ = ()

    @staticmethod
    def pure(value: Any) -> Any:
        return value

    @staticmethod
    def map(fn: Action, value: Any) -> Any:
        return fn(value)

    @staticmethod
    def lift2(fn: Put, left: Any, right: Any) -> Any:
        return fn(left, right)

    def __repr__(self) -> str:
        return "IdentityApplicative(unboxed=True)"


class _ConstUnitApp:
    """Forget reconstruction; visits are delivered to an execution-local sink."""

    __slots__ = ()

    @staticmethod
    def pure(value: Any) -> None:
        return None

    @staticmethod
    def map(fn: Action, value: Any) -> None:
        return None

    @staticmethod
    def lift2(fn: Put, left: Any, right: Any) -> None:
        return None

    def __repr__(self) -> str:
        return "ConstUnitApplicative()"


class _VisitStopped(Exception):
    """Private control signal, caught at the generic-walk boundary."""

    __slots__ = ()

    def __repr__(self) -> str:
        return "VisitStopped()"


_IDENTITY = _IdentityApp()
_CONST_UNIT = _ConstUnitApp()


def plain_dict(source: Any) -> dict[Any, Any]:
    if type(source) is not dict:
        raise TypeError("item() requires a plain dict; use lens() for a custom mapping")
    return source  # pyright: ignore[reportUnknownVariableType]


def plain_list(source: Any, operation: str = "each_list") -> list[Any]:
    if type(source) is not list:
        raise TypeError(
            f"{operation}() requires a plain list; use a custom traversal otherwise"
        )
    return source  # pyright: ignore[reportUnknownVariableType]


def lookup_item(source: Any, key: Any) -> Any:
    # get distinguishes an absent key from an exception raised by hash/equality.
    return plain_dict(source).get(key, ABSENT)


def lookup_index(source: Any, index: int) -> Any:
    values = plain_list(source, "at_index")
    return values[index] if index < len(values) else ABSENT


def put_item(source: Any, key: Any, value: Any) -> dict[Any, Any]:
    result = plain_dict(source).copy()
    result[key] = value
    return result


def _prepend_reversed(previous: Any, value: Any) -> tuple[Any, Any]:
    return value, previous


def _finish_reversed(chain: Any) -> list[Any]:
    result: list[Any] = []
    while chain is not None:
        value, chain = chain
        result.append(value)
    result.reverse()
    return result


def traverse_list(app: Applicative[Any], effect: Action, source: Any) -> Any:
    """A linear, immutable-accumulator Applicative traversal of a plain list.

    This is the default meaning of ``each_list``. Immutable cons cells avoid
    sharing a mutable accumulator between possible Applicative branches.
    The empty case preserves the original empty list under Identity.
    """
    values = plain_list(source)
    if not values:
        return app.pure(values)
    combine = app.lift2
    accumulated = app.pure(None)
    for value in values:
        accumulated = combine(_prepend_reversed, accumulated, effect(value))
    return app.map(_finish_reversed, accumulated)


class ProfunctorP[P](ABC):
    """Source-free algebra of programs, with reference derived operations.

    P is the representation chosen by a runner (ordinary function, async
    function, visitor, or checked program). Only preparation uses this
    dictionary. In particular, an async program is not a synchronous update.
    Public custom recipes deliberately retain their erased signature.
    """

    __slots__ = ()

    @abstractmethod
    def dimap(self, before: Action, after: Action, body: P) -> P: ...

    @abstractmethod
    def first(self, body: P) -> P: ...

    @abstractmethod
    def right(self, body: P) -> P: ...

    @abstractmethod
    def wander(self, walk: Walk, body: P) -> P: ...

    def lens(
        self,
        get: Action,
        put: Put,
        body: P,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> P:
        return self.dimap(
            lambda source: (get(source), source),
            lambda pair: put(pair[1], pair[0]),
            self.first(body),
        )

    def prism(
        self,
        match: Action,
        build: Action,
        body: P,
        *,
        segment: Segment | None = None,
    ) -> P:
        return self.dimap(
            match,
            lambda result: (
                cast("Miss[object]", result).value
                if isinstance(result, Miss)
                else build(result.value)
            ),
            self.right(body),
        )

    def affine(
        self, match: Action, put: Put, body: P, *, segment: Segment | None = None
    ) -> P:
        def split(source: Any) -> Any:
            result = match(source)
            if isinstance(result, Miss):
                return cast("Miss[object]", result)
            if isinstance(result, Hit):
                return Hit((cast("Hit[object]", result).value, source))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        def rebuild(result: Any) -> Any:
            if isinstance(result, Miss):
                return cast("Miss[object]", result).value
            value, source = result.value
            return put(source, value)

        return self.dimap(split, rebuild, self.right(self.first(body)))

    def item(self, key: Any, body: P) -> P:
        return self.lens(
            lambda source: plain_dict(source)[key],
            lambda source, value: put_item(source, key, value),
            body,
        )

    def each_list(self, body: P) -> P:
        return self.wander(traverse_list, body)

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"


class FunctionP(ProfunctorP[Action]):
    """Reference update interpretation using ordinary Python functions."""

    __slots__ = ()

    def dimap(self, before: Action, after: Action, body: Action) -> Action:
        def run(source: Any) -> Any:
            return after(body(before(source)))

        return run

    def first(self, body: Action) -> Action:
        def run(pair: Any) -> tuple[Any, Any]:
            return body(pair[0]), pair[1]

        return run

    def right(self, body: Action) -> Action:
        def run(choice: Any) -> Any:
            if isinstance(choice, Miss):
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                return Hit(body(cast("Hit[object]", choice).value))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: Action) -> Action:
        def run(source: Any) -> Any:
            return walk(_IDENTITY, body, source)

        return run


class FastP(FunctionP):
    """Specialize recognized update operations into direct reusable closures."""

    __slots__ = ()

    def lens(
        self,
        get: Action,
        put: Put,
        body: Action,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> Action:
        def run(source: Any) -> Any:
            return put(source, body(get(source)))

        return run

    def prism(
        self,
        match: Action,
        build: Action,
        body: Action,
        *,
        segment: Segment | None = None,
    ) -> Action:
        def run(source: Any) -> Any:
            result = match(source)
            if isinstance(result, Miss):
                return cast("Miss[object]", result).value
            if isinstance(result, Hit):
                return build(body(cast("Hit[object]", result).value))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def affine(
        self, match: Action, put: Put, body: Action, *, segment: Segment | None = None
    ) -> Action:
        def run(source: Any) -> Any:
            result = match(source)
            if isinstance(result, Miss):
                return cast("Miss[object]", result).value
            if isinstance(result, Hit):
                return put(source, body(cast("Hit[object]", result).value))
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def item(self, key: Any, body: Action) -> Action:
        def run(source: Any) -> dict[Any, Any]:
            original = plain_dict(source)
            replacement = body(original[key])
            result = original.copy()
            result[key] = replacement
            return result

        return run

    def each_list(self, body: Action) -> Action:
        def run(source: Any) -> list[Any]:
            original = plain_list(source)
            if not original:
                return original
            return [body(value) for value in original]

        return run


class VisitP(ProfunctorP[Visit]):
    """Read-only interpretation with linear collection and early termination.

    A program returns ``False`` when its visitor requested a stop. No
    reconstruction callback (including ``dimap``'s output map) is executed.
    """

    __slots__ = ()

    def dimap(self, before: Action, after: Action, body: Visit) -> Visit:
        def run(source: Any, visitor: Visitor) -> bool:
            return body(before(source), visitor)

        return run

    def first(self, body: Visit) -> Visit:
        def run(pair: Any, visitor: Visitor) -> bool:
            return body(pair[0], visitor)

        return run

    def right(self, body: Visit) -> Visit:
        def run(choice: Any, visitor: Visitor) -> bool:
            if isinstance(choice, Miss):
                return True
            if isinstance(choice, Hit):
                return body(cast("Hit[object]", choice).value, visitor)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: Visit) -> Visit:
        def run(source: Any, visitor: Visitor) -> bool:
            def effect(value: Any) -> None:
                if not body(value, visitor):
                    raise _VisitStopped()

            try:
                walk(_CONST_UNIT, effect, source)
            except _VisitStopped:
                return False
            return True

        return run

    def lens(
        self,
        get: Action,
        put: Put,
        body: Visit,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> Visit:
        def run(source: Any, visitor: Visitor) -> bool:
            return body(get(source), visitor)

        return run

    def prism(
        self,
        match: Action,
        build: Action,
        body: Visit,
        *,
        segment: Segment | None = None,
    ) -> Visit:
        def run(source: Any, visitor: Visitor) -> bool:
            result = match(source)
            if isinstance(result, Miss):
                return True
            if isinstance(result, Hit):
                return body(cast("Hit[object]", result).value, visitor)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def affine(
        self, match: Action, put: Put, body: Visit, *, segment: Segment | None = None
    ) -> Visit:
        # Read-only access does not use either reconstruction signature.
        def unused_build(value: Any) -> Any:
            return value

        return self.prism(match, unused_build, body)

    def item(self, key: Any, body: Visit) -> Visit:
        def run(source: Any, visitor: Visitor) -> bool:
            return body(plain_dict(source)[key], visitor)

        return run

    def each_list(self, body: Visit) -> Visit:
        def run(source: Any, visitor: Visitor) -> bool:
            for value in plain_list(source):
                if not body(value, visitor):
                    return False
            return True

        return run

    def __repr__(self) -> str:
        return "VisitP()"


def prepare_program[P](
    recipe: Recipe, algebra: ProfunctorP[P], body: P, *, kind: str = "program"
) -> P:
    """Interpret once, then keep only the residual callable for execution."""
    program = recipe(algebra, body)
    if not callable(program):
        raise TypeError(f"an optic recipe must produce a callable {kind}")
    return cast(P, program)


def prepare_update(
    recipe: Recipe,
    action: Action,
    backend: Backend = "fast",
) -> Action:
    """Interpret a source-free optic recipe once for a reusable update."""
    if backend == "fast":
        interpreter: FunctionP = FastP()
    elif backend == "reference":
        interpreter = FunctionP()
    else:
        raise ValueError(f"unknown update backend: {backend!r}")
    return prepare_program(recipe, interpreter, action)


def prepare_visit(recipe: Recipe) -> Visit:
    """Interpret a source-free recipe once for read-only operations."""

    def focus(value: Any, visitor: Visitor) -> bool:
        return visitor(value)

    return prepare_program(recipe, VisitP(), focus, kind="visitor program")


def collect(visit: Visit, source: Any) -> list[Any]:
    """Collect each visited focus once without repeated list concatenation."""
    values: list[Any] = []

    def append(value: Any) -> bool:
        values.append(value)
        return True

    visit(source, append)
    return values


def preview(visit: Visit, source: Any) -> tuple[bool, Any]:
    """Return presence separately from the value, so ``None`` is a focus."""
    found = False
    value: Any = None

    def first(focus: Any) -> bool:
        nonlocal found, value
        found, value = True, focus
        return False

    visit(source, first)
    return found, value
