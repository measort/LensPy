"""Field and batch validation for Pydantic v2 models (optional dependency)."""

from __future__ import annotations

import sys
from collections.abc import Callable, Hashable
from copy import deepcopy
from typing import Any, cast, get_origin

from pydantic import BaseModel, RootModel, ValidationError
from pydantic_core import ErrorDetails

if sys.version_info >= (3, 15):
    from typing import TypeForm
else:
    from typing_extensions import TypeForm

from .fields import (
    Field,
    _model_field,  # pyright: ignore[reportPrivateUsage]
)
from .results import Path, Segment, ValidationFailure, ValidationRejected

__all__ = ["pydantic_field"]


def _location(model: type[BaseModel], location: tuple[int | str, ...]) -> Path:
    if not location:
        return ()
    head, *tail = location
    if issubclass(model, RootModel):
        return (
            Segment("field", "root"),
            *(Segment("validation", part) for part in location),
        )
    if isinstance(head, str) and head in model.model_fields:
        return (Segment("field", head), *(Segment("validation", part) for part in tail))
    return tuple(Segment("validation", part) for part in location)


def _failure(model: type[BaseModel], error: ErrorDetails) -> ValidationFailure:
    return ValidationFailure(
        error["msg"], path=_location(model, error["loc"]), code=error["type"]
    )


def _rebuild_model(source: BaseModel, changes: dict[Hashable, Any]) -> BaseModel:
    return _validate_model(source, **cast("dict[str, object]", changes))


def _read_field(source: BaseModel, name: str) -> object:
    try:
        return source.__dict__[name]
    except KeyError:
        raise AttributeError(
            f"{type(source).__qualname__} has no stored field {name!r}",
            name=name,
            obj=source,
        ) from None


def _validate_model(source: BaseModel, /, **changes: object) -> BaseModel:
    model = type(source)
    payload: object
    if isinstance(source, RootModel):
        payload = changes["root"]
    else:
        # Use stored Python values. A serialization round trip may omit excluded
        # fields or transform values via serializers.
        data: dict[str, object] = dict(source.model_extra or {})
        # Name-based input has only one entry for each key.
        shadowed = [
            ValidationFailure(
                "extra shadows a declared field in name-based validation",
                path=(Segment("validation", name),),
                code="shadowed_extra",
            )
            for name in data
            if name in model.model_fields
        ]
        if shadowed:
            raise ValidationRejected(shadowed[0], *shadowed[1:])
        for name in model.model_fields:
            if name in source.__dict__:
                data[name] = source.__dict__[name]
        data.update(changes)
        payload = data

    # Nested model validators can mutate already-validated instances. Give
    # Pydantic a candidate graph it can normalize without touching the inputs.
    candidate = deepcopy(payload)
    try:
        # A fresh input runs field and model validators even with the default
        # revalidate_instances setting. Aliases are for external input.
        return model.model_validate(candidate, by_alias=False, by_name=True)
    except ValidationError as error:
        failures = [
            _failure(model, detail)
            for detail in error.errors(
                include_url=False, include_context=False, include_input=False
            )
        ]
        if not failures:
            raise
        raise ValidationRejected(failures[0], *failures[1:]) from error


def pydantic_field[S: BaseModel, A](
    model: type[S], name: str, focus_type: TypeForm[A], /
) -> Field[S, A]:
    """Match a witness to a stored field annotation; writes validate the whole model."""
    if not isinstance(model, type) or not issubclass(model, BaseModel):  # pyright: ignore[reportUnnecessaryIsInstance]
        raise TypeError("model must be a Pydantic v2 BaseModel class")
    definition = model.model_fields.get(name)
    if definition is None:
        raise ValueError(f"{model.__qualname__} has no Pydantic field {name!r}")
    plain = isinstance(focus_type, type)
    origin = get_origin(focus_type)
    if focus_type is Any or (not plain and origin is None):
        raise TypeError("focus_type must be a class or a type expression with an origin")
    if definition.annotation != focus_type:
        raise TypeError(f"{name!r} annotation does not match the supplied focus_type")
    # The field annotation and witness agree. Pydantic's storage is untyped.
    read = cast("Callable[[S, str], A]", _read_field)
    return _model_field(
        model, name, _rebuild_model, _validate_model, read=read
    )
