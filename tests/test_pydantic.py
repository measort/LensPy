"""Validation through the optional Pydantic v2 adapter."""

import unittest
from importlib.util import find_spec
from typing import ClassVar

from lenspy import (
    Err,
    Invalid,
    MissingStructure,
    Ok,
    Segment,
    Valid,
    ValidationRejected,
    at_index,
    edit,
    edit_with,
    field,
    patch,
)

HAS_PYDANTIC = find_spec("pydantic") is not None

if HAS_PYDANTIC:
    from pydantic import (
        BaseModel,
        ConfigDict,
        PrivateAttr,
        RootModel,
        ValidationError,
        computed_field,
        field_validator,
        model_validator,
    )
    from pydantic import Field as ModelField

    from lenspy.pydantic import pydantic_field

    class Bounds(BaseModel):
        model_config = ConfigDict(extra="allow", frozen=True, validate_by_name=False)
        lower: int = ModelField(alias="from", ge=0)
        upper: int = ModelField(alias="to", ge=0)
        secret: str = ModelField(exclude=True)

        candidates: ClassVar[list[tuple[int, int, str]]] = []
        _private: str = PrivateAttr("default")

        @computed_field
        @property
        def width(self) -> int:
            return self.upper - self.lower

        @model_validator(mode="after")
        def verify_width(self):
            self.candidates.append((self.lower, self.upper, self.secret))
            if self.width != 10:
                raise ValueError("width must be ten")
            return self

        def model_copy(self, **_):
            raise AssertionError("unchecked copy used")

        def model_dump(self, **_):
            raise AssertionError("serialization used instead of Python data")

    class Row(BaseModel, frozen=True):
        numbers: list[int]
        positive: int = ModelField(gt=0)
        checked: ClassVar[list[int]] = []

        @field_validator("positive")
        @classmethod
        def remember(cls, value: int):
            cls.checked.append(value)
            return value

    class Table(BaseModel, frozen=True):
        rows: list[Row]
        staged: ClassVar[list[tuple[int, ...]]] = []

        @model_validator(mode="after")
        def observe(self):
            self.staged.append(tuple(row.positive for row in self.rows))
            return self

    class NormalizingLeaf(BaseModel):
        value: int

        @model_validator(mode="after")
        def normalize(self):
            self.value += 1
            return self

    class CheckedTree(BaseModel):
        leaf: NormalizingLeaf
        label: str

        @model_validator(mode="after")
        def verify_label(self):
            if self.label == "bad":
                raise ValueError("bad label")
            return self

    class Shadowed(BaseModel):
        model_config = ConfigDict(extra="allow")
        number: int = ModelField(alias="n")
        label: str


@unittest.skipUnless(HAS_PYDANTIC, "optional Pydantic extra is absent")
class PydanticTests(unittest.TestCase):
    def test_optional_and_parameterized_type_witness(self):
        class Item(BaseModel):
            description: str | None
            groups: dict[str, list[int | None]]

        source = Item(description="first", groups={})
        description = pydantic_field(Item, "description", str | None)
        groups = pydantic_field(Item, "groups", dict[str, list[int | None]])
        self.assertIsNone(description.put(source, None).description)
        self.assertEqual(groups.put(source, {"n": [2, None]}).groups, {"n": [2, None]})
        self.assertEqual(source.model_dump(), {"description": "first", "groups": {}})
        with self.assertRaises(TypeError):
            pydantic_field(Item, "description", str)
        with self.assertRaises(TypeError):
            pydantic_field(Item, "groups", dict[str, list[str]])
        with self.assertRaises(ValidationRejected):
            groups.put(source, {"n": ["bad"]})

    def test_model_validation_uses_final_candidate_and_preserves_python_values(self):
        source = Bounds.model_validate(
            {"from": 1, "to": 11, "secret": "stored", "extra": 7}
        )
        source._private = "source state"
        lower = field(pydantic_field(Bounds, "lower", int))
        upper = field(pydantic_field(Bounds, "upper", int))

        Bounds.candidates.clear()
        with self.assertRaises(ValidationRejected) as raised:
            lower.set(21)(source)
        self.assertIsInstance(raised.exception.__cause__, ValidationError)
        self.assertEqual(raised.exception.failures[0].path, ())
        self.assertEqual(Bounds.candidates, [(21, 11, "stored")])

        Bounds.candidates.clear()
        replacement = patch(edit(lower, 21), edit(upper, 31))(source).value
        self.assertEqual(Bounds.candidates, [(21, 31, "stored")])
        self.assertEqual(
            (replacement.lower, replacement.upper, replacement.width), (21, 31, 10)
        )
        self.assertEqual(replacement.secret, "stored")
        self.assertEqual(replacement.model_extra, {"extra": 7})
        self.assertEqual(replacement._private, "default")
        self.assertEqual(
            (source.lower, source.upper, source._private), (1, 11, "source state")
        )
        self.assertIsNot(replacement, source)

    def test_existing_invalid_fields_are_revalidated_and_keep_error_paths(self):
        source = Bounds.model_construct(lower=-1, upper=-2, secret="stored")
        secret = field(pydantic_field(Bounds, "secret", str))
        Bounds.candidates.clear()
        failed = secret.modify_result(Ok)(source)
        self.assertIsInstance(failed, Err)
        self.assertEqual(failed.error.path, (Segment("field", "lower"),))
        self.assertEqual(failed.error.code, "greater_than_equal")
        invalid = secret.modify_validated(Valid)(source)
        self.assertIsInstance(invalid, Invalid)
        self.assertEqual(
            [(failure.path, failure.code) for failure in invalid.errors],
            [
                ((Segment("field", "lower"),), "greater_than_equal"),
                ((Segment("field", "upper"),), "greater_than_equal"),
            ],
        )
        self.assertEqual(patch(edit(secret, "changed"))(source), invalid)
        self.assertEqual(Bounds.candidates, [])
        self.assertEqual(source.secret, "stored")

    def test_missing_pydantic_field_is_structural_and_no_validator_runs(self):
        source = Bounds.model_construct(upper=10, secret="stored")
        lower = field(pydantic_field(Bounds, "lower", int))
        Bounds.candidates.clear()
        missing = MissingStructure((Segment("field", "lower"),))
        self.assertEqual(lower.modify_result(Ok)(source), Err(missing))
        self.assertEqual(patch(edit(lower, 2))(source), Invalid((missing,)))
        self.assertEqual(Bounds.candidates, [])

    def test_extra_cannot_stand_in_for_a_missing_declared_field(self):
        source = Shadowed.model_validate({"n": 4, "number": 99, "label": "old"})
        del source.number
        number = field(pydantic_field(Shadowed, "number", int))
        calls = []

        def change(value):
            calls.append(value)
            return value + 1

        with self.assertRaises(AttributeError):
            number.view(source)
        with self.assertRaises(AttributeError):
            number.set(5)(source)
        missing = MissingStructure((Segment("field", "number"),))
        self.assertEqual(
            number.modify_result(lambda value: Ok(change(value)))(source), Err(missing)
        )
        self.assertEqual(patch(edit_with(number, change))(source), Invalid((missing,)))
        self.assertEqual(calls, [])
        self.assertEqual(source.model_extra, {"number": 99})

    def test_shadowed_extra_rejects_write_without_losing_value(self):
        source = Shadowed.model_validate({"n": 4, "number": 99, "label": "old"})
        label = field(pydantic_field(Shadowed, "label", str))
        number = field(pydantic_field(Shadowed, "number", int))
        self.assertEqual(number.view(source), 4)

        with self.assertRaises(ValidationRejected) as caught:
            label.set("new")(source)
        invalid = patch(edit(label, "new"))(source)
        self.assertIsInstance(invalid, Invalid)
        issue = caught.exception.failures[0]
        self.assertEqual(invalid.errors, (issue,))
        self.assertEqual(label.modify_result(lambda _: Ok("new"))(source), Err(issue))
        self.assertEqual(
            (issue.code, issue.path),
            ("shadowed_extra", (Segment("validation", "number"),)),
        )
        self.assertEqual(
            (source.number, source.label, source.model_extra),
            (4, "old", {"number": 99}),
        )

    def test_nested_validator_isolates_source_and_supplied_values(self):
        source = CheckedTree(leaf={"value": 1}, label="good")
        label = field(pydantic_field(CheckedTree, "label", str))
        leaf = field(pydantic_field(CheckedTree, "leaf", NormalizingLeaf))
        original_leaf = source.leaf
        replacement = NormalizingLeaf(value=10)

        invalid = patch(edit(label, "bad"))(source)
        self.assertIsInstance(invalid, Invalid)
        self.assertEqual(invalid.errors[0].code, "value_error")
        self.assertIs(source.leaf, original_leaf)
        self.assertEqual(original_leaf.value, 2)

        invalid = patch(edit(leaf, replacement), edit(label, "bad"))(source)
        self.assertIsInstance(invalid, Invalid)
        self.assertEqual(replacement.value, 11)

        for backend in ("fast", "reference"):
            updated = label.set("new", backend=backend)(source)
            self.assertEqual((updated.leaf.value, updated.label), (3, "new"))
            self.assertIsNot(updated.leaf, original_leaf)
            self.assertEqual((original_leaf.value, source.label), (2, "good"))

    def test_root_model_validator_cannot_mutate_supplied_value_on_rejection(self):
        class Numbers(RootModel[list[int]]):
            @model_validator(mode="before")
            @classmethod
            def check(cls, value):
                if isinstance(value, list) and value and value[0] < 0:
                    value.append(0)
                    raise ValueError("negative")
                return value

        source = Numbers([1])
        root = field(pydantic_field(Numbers, "root", list[int]))
        replacement = [-1]
        rejected = root.modify_result(lambda _: Ok(replacement))(source)
        self.assertIsInstance(rejected, Err)
        self.assertEqual(rejected.error.code, "value_error")
        self.assertEqual((source.root, replacement), ([1], [-1]))

    def test_nested_adapter_uses_final_models_and_prefixes_parent_paths(self):
        first, second = Row(numbers=[1], positive=1), Row(numbers=[2], positive=2)
        source = Table(rows=[first, second])
        rows = field(pydantic_field(Table, "rows", list[Row]))
        positive = field(pydantic_field(Row, "positive", int))
        numbers = field(pydantic_field(Row, "numbers", list[int]))
        left, right = rows >> at_index(0, Row), rows >> at_index(1, Row)
        Row.checked.clear()
        Table.staged.clear()

        batch = patch(
            edit(left >> positive, 11),
            edit(left >> numbers >> at_index(0, int), 10),
            edit(right >> positive, 12),
        )
        updated = batch(source).value
        self.assertEqual(Row.checked, [11, 12])
        self.assertEqual(Table.staged, [(11, 12)])
        self.assertEqual(updated.rows[0].numbers, [10])
        self.assertEqual(source.rows[0].numbers, [1])

        Row.checked.clear()
        Table.staged.clear()
        invalid = patch(edit(left >> positive, 0), edit(right >> positive, -1))(source)
        self.assertIsInstance(invalid, Invalid)
        self.assertEqual(
            [failure.path for failure in invalid.errors],
            [
                (
                    Segment("field", "rows"),
                    Segment("index", 0),
                    Segment("field", "positive"),
                ),
                (
                    Segment("field", "rows"),
                    Segment("index", 1),
                    Segment("field", "positive"),
                ),
            ],
        )
        self.assertEqual(Table.staged, [])
        self.assertEqual([row.positive for row in source.rows], [1, 2])

    def test_native_nested_locations_and_root_models_are_supported(self):
        root_type = RootModel[list[int]]
        source = root_type([1, 2])
        root = field(pydantic_field(root_type, "root", list[int]))
        self.assertEqual(
            patch(edit(root >> at_index(0, int), 5))(source).value.root, [5, 2]
        )
        error = root.modify_result(lambda _: Ok([1, "bad"]))(source).error
        self.assertEqual(
            error.path, (Segment("field", "root"), Segment("validation", 1))
        )
        self.assertEqual(source.root, [1, 2])

    def test_schema_contract_and_unexpected_validator_exceptions(self):
        with self.assertRaises(ValueError):
            pydantic_field(Bounds, "width", int)
        with self.assertRaises(TypeError):
            pydantic_field(Bounds, "lower", str)
        with self.assertRaises(TypeError):
            pydantic_field(dict, "x", int)

        error = TypeError("validator bug")

        class Broken(BaseModel):
            value: int

            @field_validator("value")
            @classmethod
            def fail(cls, value: int):
                if value == 2:
                    raise error
                return value

        focus = field(pydantic_field(Broken, "value", int))
        with self.assertRaises(TypeError) as caught:
            focus.modify_result(lambda _: Ok(2))(Broken(value=1))
        self.assertIs(caught.exception, error)
