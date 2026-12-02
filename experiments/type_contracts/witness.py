"""Shared positive contracts, also usable against an unmodified a7 install."""

from typing import assert_type

from pydantic import BaseModel

from lenspy import Field
from lenspy.pydantic import pydantic_field


class Item(BaseModel):
    description: str | None
    scores: list[int]
    groups: dict[str, list[int | None]]


description = pydantic_field(Item, "description", str | None)
scores = pydantic_field(Item, "scores", list[int])
groups = pydantic_field(Item, "groups", dict[str, list[int | None]])

assert_type(description, Field[Item, str | None])
assert_type(scores, Field[Item, list[int]])
assert_type(groups, Field[Item, dict[str, list[int | None]]])
assert_type(description.optic().set(None)(Item(description="a", scores=[], groups={})), Item)
