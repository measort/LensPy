from typing import assert_type

from lenspy import Field
from selector import Selector, View
from witness import Item, description


class ItemView(View[Item]):
    description = Selector(description)


assert_type(ItemView.description, Field[Item, str | None])
assert_type(ItemView(Item(description="a", scores=[], groups={})).description, str | None)
