"""Explicit typed fields for existing models.

Field tokens carry ordinary getters and rebuilding functions. They do not
install descriptors or require a model base class. ``dataclass_field`` is a
narrow convenience for concretely annotated, init-enabled dataclass fields;
more complex models can declare ``Field`` directly.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
from dataclasses import dataclass, is_dataclass, replace
from dataclasses import field as data_field
from dataclasses import fields as dataclass_fields
from typing import Any, cast, get_type_hints

from ._display import safe_repr
from ._engine import ABSENT
from ._patches import Rebuild, Slot
from .optics import (
    Lens,
    _lens,  # pyright: ignore[reportPrivateUsage]
    lens,
)
from .results import Segment

__all__ = ["Field", "dataclass_field", "field"]


@dataclass(frozen=True, slots=True, repr=False)
class Field[S, A]:
    """A typed access/rebuild token. Creating or printing it reads no source.

    The callback contract is the same as for a monomorphic lens. ``put`` must
    preserve the intended model invariants and must not mutate ``source``.
    Field does not prove these laws or turn ordinary models into validators.
    """

    name: str
    get: Callable[[S], A]
    put: Callable[[S, A], S]
    _slot: Slot | None = data_field(default=None, init=False, compare=False, repr=False)

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name:  # pyright: ignore[reportUnnecessaryIsInstance]
            raise ValueError("Field name must be a nonempty string")
        if not callable(self.get) or not callable(self.put):
            raise TypeError("Field get and put must be callable")

    def optic(self) -> Lens[S, A]:
        """Create an unbound lens; do not call either model callback."""
        if self._slot is not None:
            return _lens(self.get, self.put, self.name, self._slot.segment, self._slot)
        return lens(self.get, self.put, name=self.name)

    def __repr__(self) -> str:
        return f"Field({safe_repr(self.name)})"


def field[S, A](token: Field[S, A], /) -> Lens[S, A]:
    """Lift an explicit field token into a lens."""
    return token.optic()


def dataclass_field[S, A](
    model: type[S],
    name: str,
    focus_type: type[A],
    /,
) -> Field[S, A]:
    """Declare a typed token for one concretely annotated dataclass field.

    ``focus_type`` is an explicit type witness. The annotation is checked at
    token construction time; no model instance or getter is evaluated. Only
    ordinary class annotations are supported here. Use an explicit ``Field``
    for unions, parameterized containers, custom reconstruction, or validation.

    Rebuilding delegates to ``dataclasses.replace`` and therefore runs the
    model's initializer and ``__post_init__``. Models with additional required
    InitVars or incompatible custom initializers need an explicit ``Field``.
    No runtime validation/coercion of the replacement value is performed.
    """
    if not isinstance(model, type) or not is_dataclass(model):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError("model must be a dataclass class")
    if not isinstance(name, str) or not name:  # pyright: ignore[reportUnnecessaryIsInstance]
        raise ValueError("field name must be a nonempty string")
    if focus_type is Any or not isinstance(focus_type, type):  # pyright: ignore[reportUnnecessaryComparison, reportUnnecessaryIsInstance]
        raise TypeError("focus_type must be a concrete class; use an explicit Field")

    definitions = {
        definition.name: definition for definition in dataclass_fields(model)
    }
    definition = definitions.get(name)
    if definition is None:
        raise ValueError(f"{model.__qualname__} has no dataclass field {name!r}")
    if not definition.init:
        raise ValueError(
            f"{name!r} is init=False; provide an explicit rebuilding function"
        )

    try:
        annotations = get_type_hints(model, include_extras=True)
    except (NameError, TypeError) as error:
        raise TypeError(
            "Dataclass annotations could not be resolved; use an explicit Field"
        ) from error
    annotation = annotations.get(name)
    if annotation is Any or not isinstance(annotation, type):
        raise TypeError(
            f"{name!r} has a non-concrete annotation; use an explicit Field"
        )
    if annotation is not focus_type:
        raise TypeError(f"{name!r} annotation does not match the supplied focus_type")

    return _model_field(model, name, focus_type, _replace_dataclass, replace)


def _replace_dataclass(source: Any, changes: dict[Hashable, Any]) -> Any:
    return replace(source, **cast("dict[str, Any]", changes))


def _model_field[S, A](
    model: type[S],
    name: str,
    focus_type: type[A],
    rebuild: Rebuild,
    replace_fields: Callable[..., object],
    *,
    read: Callable[[S, str], object] = getattr,
) -> Field[S, A]:
    def get(source: S) -> A:
        if not isinstance(source, model):
            raise TypeError(f"expected an instance of {model.__qualname__}")
        return cast(A, read(source, name))

    def lookup(source: S) -> Any:
        if not isinstance(source, model):
            raise TypeError(f"expected an instance of {model.__qualname__}")
        try:
            return read(source, name)
        except AttributeError:
            return ABSENT

    def put(source: S, replacement: A) -> S:
        if not isinstance(source, model):
            raise TypeError(f"expected an instance of {model.__qualname__}")
        return cast(S, replace_fields(source, **{name: replacement}))

    token = Field(f"{model.__qualname__}.{name}", get, put)
    object.__setattr__(token, "_slot", Slot(Segment("field", name), lookup, rebuild))
    return token
