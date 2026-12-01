"""Existing model interoperability through explicit typed fields."""

import unittest
from dataclasses import dataclass, replace
from dataclasses import field as dc_field
from typing import Any

from lenspy import Field, dataclass_field, field


@dataclass(frozen=True, slots=True)
class Model:
    count: int
    retained: list[int]
    derived: int = dc_field(default=0, init=False)


class FieldTests(unittest.TestCase):
    def test_explicit_token_prepares_without_access_and_rebuilds_once(self) -> None:
        events = []

        def get(source):
            events.append("get")
            return source.count

        def put(source, value):
            events.append("put")
            return replace(source, count=value)

        token = Field("Model.count", get, put)
        optic = field(token)
        update = optic.modify(lambda value: value + 1)
        self.assertIn("Model.count", repr(token))
        self.assertEqual(events, [])
        source = Model(2, [99])
        result = update(source)
        self.assertEqual(events, ["get", "put"])
        self.assertEqual(result.count, 3)
        self.assertEqual(source.count, 2)
        self.assertIs(result.retained, source.retained)

    def test_dataclass_field_integrates_without_model_base_class(self) -> None:
        token = dataclass_field(Model, "count", int)
        optic = token.optic()
        source = Model(10, [5])
        self.assertEqual(optic.view(source), 10)
        result = optic.set(20)(source)
        self.assertEqual(result, Model(20, [5]))
        self.assertIs(result.retained, source.retained)
        self.assertEqual(source.count, 10)

    def test_dataclass_schema_errors_fail_at_token_construction(self) -> None:
        for name, witness, error in (
            ("missing", int, ValueError),
            ("derived", int, ValueError),
            ("count", str, TypeError),
            ("retained", list, TypeError),
            ("count", Any, TypeError),
        ):
            with self.subTest(name=name, witness=witness), self.assertRaises(error):
                dataclass_field(Model, name, witness)

    def test_dataclass_adapter_rejects_wrong_model_and_non_dataclasses(self) -> None:
        with self.assertRaises(TypeError):
            dataclass_field(dict, "count", int)
        optic = dataclass_field(Model, "count", int).optic()
        with self.assertRaises(TypeError):
            optic.view({"count": 1})

    def test_invalid_explicit_token_reports_contract_error(self) -> None:
        with self.assertRaises(ValueError):
            Field("", lambda value: value, lambda source, value: value)
        with self.assertRaises(TypeError):
            Field("bad", None, lambda source, value: value)


if __name__ == "__main__":
    unittest.main()
