"""Validate a candidate before mutating the existing ORM identity."""

from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError

from app.models import Item, ItemPublic


def apply_candidate(row: Item, changes: dict[str, Any]) -> None:
    if not changes:
        return
    source = row.model_dump()
    candidate = source | changes
    try:
        checked = ItemPublic.model_validate(candidate)
    except ValidationError as error:
        detail = [
            {"loc": ["body", *entry["loc"]], "msg": entry["msg"], "type": entry["type"]}
            for entry in error.errors(include_url=False, include_context=False, include_input=False)
        ]
        raise HTTPException(status_code=422, detail=detail) from error
    row.sqlmodel_update({name: getattr(checked, name) for name in changes})
