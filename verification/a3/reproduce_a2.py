"""Reproduce the review findings with the exact a2 source on PYTHONPATH."""

import argparse
import sys
from functools import partial

from lenspy import Invalid, Ok, Segment, Valid, edit, edit_with, field, item, patch


def reproduce_core():
    key = float("nan")
    calls = []

    def increment(value):
        calls.append(value)
        return value + len(calls)

    try:
        batch = patch(
            edit_with(item(key, int), increment),
            edit_with(item(key, int), increment),
        )
    except ValueError as error:
        assert Segment("key", key) == Segment("key", key)
        print("P2 same-key overlap rejected:", error)
    else:
        assert Segment("key", key) != Segment("key", key)
        outcome = batch({key: 1})
        assert outcome == Valid({key: 3}) and calls == [1, 1]
        print("P2 same-key overlap accepted, callbacks and result:", calls, outcome)

    count = item("count", int)
    callback = abs
    for _ in range(1100):
        callback = partial(callback)
        callback.marker = True
    for prepare in (count.modify, count.modify_result):
        try:
            prepare(callback)
        except RecursionError:
            print(f"P3 {prepare.__name__}: RecursionError before execution")
        else:
            raise AssertionError("a2 unexpectedly prepared the deep partial chain")


def reproduce_pydantic():
    import pydantic
    from pydantic import BaseModel, ConfigDict, Field, model_validator

    from lenspy.pydantic import pydantic_field

    print("Pydantic", pydantic.__version__)

    class Leaf(BaseModel):
        value: int

        @model_validator(mode="after")
        def normalize(self):
            self.value += 1
            return self

    class Tree(BaseModel):
        leaf: Leaf
        label: str

        @model_validator(mode="after")
        def check_label(self):
            if self.label == "bad":
                raise ValueError("bad label")
            return self

    class Aliased(BaseModel):
        model_config = ConfigDict(extra="allow")
        number: int = Field(alias="n")
        label: str

    source = Tree(leaf={"value": 1}, label="good")
    label = field(pydantic_field(Tree, "label", str))
    leaf_value = field(pydantic_field(Tree, "leaf", Leaf)) >> field(
        pydantic_field(Leaf, "value", int)
    )
    before = source.leaf.value
    outcome = patch(edit(label, "bad"))(source)
    assert isinstance(outcome, Invalid)
    assert (before, source.leaf.value) == (2, 3)
    print("P1 rejected patch changed source leaf:", before, "->", source.leaf.value)

    twice = patch(edit(leaf_value, 10))(source)
    assert isinstance(twice, Valid) and twice.value.leaf.value == 12
    print("P2 nested normalization for replacement 10:", twice.value.leaf.value)

    source_alias = Aliased.model_validate({"n": 4, "number": 99, "label": "old"})
    alias_label = field(pydantic_field(Aliased, "label", str))
    updated_alias = alias_label.set("new")(source_alias)
    assert (
        source_alias.model_extra == {"number": 99} and updated_alias.model_extra == {}
    )
    print(
        "P2 shadowed extra:", source_alias.model_extra, "->", updated_alias.model_extra
    )

    number = field(pydantic_field(Aliased, "number", int))
    del source_alias.number
    calls = []

    def replace(value):
        calls.append(value)
        return Ok(5)

    assert number.view(source_alias) == 99
    changed = number.modify_result(replace)(source_alias)
    assert isinstance(changed, Ok) and changed.value.number == 5 and calls == [99]
    assert isinstance(patch(edit(number, 5))(source_alias), Valid)
    print("P2 missing declared field was read via extra, callback values:", calls)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--core-only", action="store_true")
    args = parser.parse_args()
    print("Python", sys.version.split()[0])
    reproduce_core()
    if not args.core_only:
        reproduce_pydantic()
