"""Run as a script or through unittest discovery in this experiment directory."""

import unittest
from dataclasses import dataclass, replace

from sqlalchemy import inspect
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from lenspy import Field, dataclass_field
from selector import Selector, View
from selector_contract import ItemView
from witness import Item, description


class SelectorTests(unittest.TestCase):
    def test_pydantic(self) -> None:
        item = Item(description="demo", scores=[], groups={})
        self.assertIs(ItemView.description, description)
        self.assertEqual(ItemView(item).description, "demo")
        self.assertIsNone(ItemView.description.put(item, None).description)
        self.assertEqual(item.model_dump()["description"], "demo")

    def test_dataclass(self) -> None:
        @dataclass(frozen=True, slots=True)
        class Place:
            name: str

        original_slot = Place.name

        class PlaceView(View[Place]):
            name = Selector(dataclass_field(Place, "name", str))

        place = Place("A")
        self.assertEqual(PlaceView(place).name, "A")
        self.assertEqual(PlaceView.name.put(place, "B"), replace(place, name="B"))
        self.assertIs(Place.name, original_slot)

    def test_transient_mapped_instance(self) -> None:
        class Base(DeclarativeBase):
            pass

        class Row(Base):
            __tablename__ = "rows"
            id: Mapped[int] = mapped_column(primary_key=True)
            name: Mapped[str]

        column = Row.name

        def rename(row: Row, value: str) -> Row:
            return Row(id=row.id, name=value)

        class RowView(View[Row]):
            name = Selector(Field("name", lambda row: row.name, rename))

        row = Row(id=1, name="A")
        self.assertTrue(inspect(row).transient)
        self.assertEqual(RowView(row).name, "A")
        self.assertEqual(RowView.name.put(row, "B").name, "B")
        self.assertIs(Row.name, column)
        self.assertEqual((Row.name == "A").left.key, "name")


if __name__ == "__main__":
    unittest.main()
