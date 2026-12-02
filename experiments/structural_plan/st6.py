"""Backend-parametric callback-independent Profunctor recipe binders."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lenspy import Update
from lenspy._display import callable_name
from lenspy._engine import Action, Backend, FastP, FunctionP, ProfunctorP, Put, Walk


type Binder = Callable[[Action], Action]


class _BinderP(ProfunctorP[Binder]):
    """Lift any ordinary function Profunctor into a callback Binder algebra."""

    __slots__ = ("_delegate",)

    def __init__(self, delegate: ProfunctorP[Action]) -> None:
        self._delegate = delegate

    def dimap(self, before: Action, after: Action, body: Binder) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.dimap(before, after, body(operation))

    def first(self, body: Binder) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.first(body(operation))

    def right(self, body: Binder) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.right(body(operation))

    def wander(self, walk: Walk, body: Binder) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.wander(walk, body(operation))

    def lens(
        self,
        get: Action,
        put: Put,
        body: Binder,
        *,
        segment=None,
        lookup=None,
    ) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.lens(
            get, put, body(operation), segment=segment, lookup=lookup
        )

    def prism(
        self,
        match: Action,
        build: Action,
        body: Binder,
        *,
        segment=None,
    ) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.prism(
            match, build, body(operation), segment=segment
        )

    def affine(
        self,
        match: Action,
        put: Put,
        body: Binder,
        *,
        segment=None,
    ) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.affine(
            match, put, body(operation), segment=segment
        )

    def item(self, key: Any, body: Binder) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.item(key, body(operation))

    def each_list(self, body: Binder) -> Binder:
        delegate = self._delegate
        return lambda operation: delegate.each_list(body(operation))


@dataclass(frozen=True, slots=True)
class PreparedOptic:
    """A prepared recipe with a backend-specific callback Binder."""

    _bind: Binder
    _description: str
    backend: Backend

    def bind(self, operation: Callable[[Any], Any]) -> Update[Any, Any]:
        return Update(
            self._bind(operation),
            f"{self._description}, modify={callable_name(operation)}",
            self.backend,
        )

    def __repr__(self) -> str:
        return f"PreparedOptic({self._description}, backend={self.backend!r})"


def prepare_optic(
    optic: Any,
    /,
    *,
    backend: Backend = "fast",
    assume_pure_recipe: bool = False,
) -> PreparedOptic:
    """Prepare a callback-independent binder for the selected Update backend.

    Caching recipe interpretation changes how often user-extensible recipe
    code executes. The caller must explicitly assert that interpretation is
    pure and stable. The delegate preserves the chosen backend's ordinary
    FunctionP or FastP semantics.
    """
    if not assume_pure_recipe:
        raise ValueError("prepared recipe caching requires assume_pure_recipe=True")
    if backend == "fast":
        delegate: ProfunctorP[Action] = FastP()
    elif backend == "reference":
        delegate = FunctionP()
    else:
        raise ValueError(f"unknown backend: {backend!r}")

    binder = optic._recipe(_BinderP(delegate), lambda operation: operation)
    if not callable(binder):
        raise TypeError("optic recipe did not produce a callback binder")
    return PreparedOptic(binder, optic._render_description(), backend)
