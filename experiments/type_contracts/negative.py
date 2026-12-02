"""Each marked operation must produce a diagnostic on that exact line."""

from lenspy.pydantic import pydantic_field
from selector_contract import ItemView
from witness import Item, description, groups, scores


def rejected(item: Item) -> None:
    description.put(item, 123)  # E: optional string replacement
    scores.put(item, ["1"])  # E: container element
    groups.put(item, {"x": ["bad"]})  # E: nested container element
    pydantic_field(Item, "scores", [1])  # E: ordinary value is not a type expression
    ItemView.description.get("a")  # E: class access retains the source type
