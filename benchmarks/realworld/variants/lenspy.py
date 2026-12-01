"""Validate a candidate before mutating the existing ORM identity."""

from typing import Any

from fastapi import HTTPException
from pydantic import ValidationError

from app.models import Item, ItemPublic
from lenspy import Invalid, edit, item, patch


FIELDS = {name: item(name, object) for name in ("title", "description")}


def apply_candidate(row: Item, changes: dict[str, Any]) -> None:
    if not changes:
        return
    source = row.model_dump()
    edits = [edit(FIELDS[name], value) for name, value in changes.items()]
    result = patch(edits[0], *edits[1:])(source)
    if isinstance(result, Invalid):
        raise RuntimeError("stored Item fields no longer match ItemUpdate")
    candidate = result.value
    try:
        checked = ItemPublic.model_validate(candidate)
    except ValidationError as error:
        detail = [
            {"loc": ["body", *entry["loc"]], "msg": entry["msg"], "type": entry["type"]}
            for entry in error.errors(include_url=False, include_context=False, include_input=False)
        ]
        raise HTTPException(status_code=422, detail=detail) from error
    row.sqlmodel_update({name: getattr(checked, name) for name in changes})
