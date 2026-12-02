"""Experimental callback-independent interpretation of LensPy recipes.

The prepared object stores a binder: a function from a focus callback to the
ordinary fast Update runner. Recipe interpretation happens once, while each
callback binding still creates an independent Update.
"""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, cast

from lenspy import Update
from lenspy._display import callable_name
from lenspy._engine import (
    ABSENT,
    Action,
    FastP,
    ProfunctorP,
    Put,
    Recipe,
    Walk,
    _IDENTITY,
    plain_dict,
    plain_list,
    put_item,
)
from lenspy.results import Hit, Miss


type Binder = Callable[[Action], Action]


class _FastBinderP(ProfunctorP[Binder]):
    """A fast algebra whose representation is callback -> source runner."""

    __slots__ = ()

    def dimap(self, before: Action, after: Action, body: Binder) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> Any:
                return after(run_focus(before(source)))

            return run

        return bind

    def first(self, body: Binder) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(pair: Any) -> tuple[Any, Any]:
                return run_focus(pair[0]), pair[1]

            return run

        return bind

    def right(self, body: Binder) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(choice: Any) -> Any:
                if isinstance(choice, Miss):
                    return choice
                if isinstance(choice, Hit):
                    return Hit(run_focus(cast(Hit[Any], choice).value))
                raise TypeError("a matcher must return Hit(focus) or Miss(target)")

            return run

        return bind

    def wander(self, walk: Walk, body: Binder) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> Any:
                return walk(_IDENTITY, run_focus, source)

            return run

        return bind

    def lens(
        self,
        get: Action,
        put: Put,
        body: Binder,
        *,
        segment=None,
        lookup=None,
    ) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> Any:
                return put(source, run_focus(get(source)))

            return run

        return bind

    def prism(
        self,
        match: Action,
        build: Action,
        body: Binder,
        *,
        segment=None,
    ) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> Any:
                result = match(source)
                if isinstance(result, Miss):
                    return result.value
                if isinstance(result, Hit):
                    return build(run_focus(cast(Hit[Any], result).value))
                raise TypeError("a matcher must return Hit(focus) or Miss(target)")

            return run

        return bind

    def affine(
        self,
        match: Action,
        put: Put,
        body: Binder,
        *,
        segment=None,
    ) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> Any:
                result = match(source)
                if isinstance(result, Miss):
                    return result.value
                if isinstance(result, Hit):
                    return put(source, run_focus(cast(Hit[Any], result).value))
                raise TypeError("a matcher must return Hit(focus) or Miss(target)")

            return run

        return bind

    def item(self, key: Any, body: Binder) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> dict[Any, Any]:
                original = plain_dict(source)
                replacement = run_focus(original[key])
                result = original.copy()
                result[key] = replacement
                return result

            return run

        return bind

    def each_list(self, body: Binder) -> Binder:
        def bind(operation: Action) -> Action:
            run_focus = body(operation)

            def run(source: Any) -> list[Any]:
                original = plain_list(source)
                if not original:
                    return original
                return [run_focus(value) for value in original]

            return run

        return bind


@dataclass(frozen=True, slots=True)
class PreparedOptic:
    """A source-free, callback-independent prepared recipe."""

    _bind: Binder
    _description: str

    def bind(self, operation: Callable[[Any], Any]) -> Update[Any, Any]:
        run = self._bind(operation)
        return Update(
            run,
            f"{self._description}, modify={callable_name(operation)}",
            "fast",
        )

    def __repr__(self) -> str:
        return f"PreparedOptic({self._description})"


def prepare_optic(optic: Any, /, *, assume_pure_recipe: bool = False) -> PreparedOptic:
    """Interpret one optic recipe once, requiring an explicit purity assertion.

    Recipe constructors are user-extensible. Caching their interpretation
    changes how often recipe code runs, so the caller must explicitly assert
    that preparation is pure and stable for this optic.
    """
    if not assume_pure_recipe:
        raise ValueError("prepared recipe caching requires assume_pure_recipe=True")
    binder = optic._recipe(_FastBinderP(), lambda operation: operation)
    if not callable(binder):
        raise TypeError("optic recipe did not produce a callback binder")
    return PreparedOptic(binder, optic._render_description())
