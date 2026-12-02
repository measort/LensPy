"""Single-exporter experiment for nbformat 5.10.4 and fastjsonschema 2.22.3."""

import hashlib
import json
import sys
import warnings
from contextlib import nullcontext
from copy import deepcopy
from types import FunctionType
from unittest.mock import patch

import fastjsonschema
from nbformat import json_compat, validator, v4


# SHA-256 of the complete order-preserving serialization of nbformat's
# packaged v4.4 and v4.5 schemas after _relax_additional_properties.
TRUSTED = {
    "cf6deba49e5d432a0267c3213de4b24dd106179a2f10c40f4db6af6a72c2663c": 4,
    "ab5feb7f59970913e2e0d788a84eb616575675314590a36d504d9473b0a17c21": 5,
}


def plain_local_json(value):
    kind = type(value)
    if kind is dict:
        for key, item in value.items():
            if type(key) is not str:
                return False
            if key == "$ref" and (type(item) is not str or not item.startswith("#/")):
                return False
            if key in ("id", "$id") and type(item) is str:
                return False
            if not plain_local_json(item):
                return False
        return True
    if kind is list:
        return all(plain_local_json(item) for item in value)
    return kind in (str, bool, int, type(None))


def snapshot(schema):
    if type(schema) is not dict:
        return None
    try:
        if plain_local_json(schema):
            return json.dumps(schema, separators=(",", ":"), ensure_ascii=True).encode(
                "ascii"
            )
    except (RecursionError, ValueError):
        # A cyclic, deep or otherwise unencodable non-packaged object goes
        # through the original compiler, including its normal error behavior.
        pass
    return None


class RelaxedCompileReuse:
    """One retained compiler result, shared only within the scoped experiment."""

    def __init__(self):
        self.key = self.compiled = self.minor = None
        self.hits = self.misses = self.fallbacks = 0

    def activate(self):
        # Replace the reference used by FastJsonSchemaValidator.__init__ only.
        # Its fresh wrapper and jsonschema fallback are constructed as usual.
        return patch.object(json_compat, "fastjsonschema", self)

    def compile(self, *args, **kwargs):
        key = snapshot(args[0]) if len(args) == 1 and not kwargs else None
        if key is not None:
            if key == self.key:
                self.hits += 1
                return self.compiled
            minor = TRUSTED.get(hashlib.sha256(key).hexdigest())
            if minor is not None:
                self.misses += 1
                result = fastjsonschema.compile(*args)
                self.key, self.compiled, self.minor = key, result, minor
                return result
        self.fallbacks += 1
        return fastjsonschema.compile(*args, **kwargs)

    def report(self):
        generated = []
        if self.compiled is not None:
            scope = self.compiled.__globals__
            generated = [
                f
                for f in scope.values()
                if type(f) is FunctionType and f.__globals__ is scope
            ]
        return {
            "calls": self.hits + self.misses + self.fallbacks,
            "hits": self.hits,
            "misses": self.misses,
            "fallbacks": self.fallbacks,
            "entries": int(self.compiled is not None),
            "schema_minor": self.minor,
            "snapshot_bytes": len(self.key or b""),
            "generated_functions": len(generated),
            "shallow_generated_code_bytes": sum(
                sys.getsizeof(f.__code__) for f in generated
            ),
        }


def validation_trace(scope):
    root = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []}
    cell = {"id": "stable", "cell_type": "markdown", "source": "text", "metadata": {}}
    cases = [
        root,
        {**root, "cells": [cell], "extra_in_relaxed": True},
        {**root, "metadata": 0},
        {**root, "cells": [{**cell, "source": 4}]},
        {**root, "cells": [{**cell, "cell_type": "code", "outputs": [False]}]},
    ]
    trace = []
    with patch.dict(validator.validators, clear=True), scope:
        for original in cases:
            data = deepcopy(original)
            with warnings.catch_warnings(record=True) as seen:
                warnings.simplefilter("always")
                try:
                    returned = validator.validate(
                        data, relax_add_props=True, repair_duplicate_cell_ids=False
                    )
                    outcome = ("ok", returned)
                except json_compat.ValidationError as exc:
                    outcome = (
                        type(exc).__name__,
                        str(exc),
                        list(exc.path),
                        list(exc.schema_path),
                    )
            trace.append(
                (outcome, data, [(w.category.__name__, str(w.message)) for w in seen])
            )
    return trace


def verify_compile_contract():
    """Differential controls run outside measured export loops."""
    before = json_compat.fastjsonschema
    cache = RelaxedCompileReuse()
    expected = validation_trace(nullcontext())
    actual = validation_trace(cache.activate())
    assert actual == expected and json_compat.fastjsonschema is before
    assert [entry[0][0] for entry in actual].count("ok") == 2
    assert any(warnings_seen for _, _, warnings_seen in actual)
    assert cache.hits > 0

    cache = RelaxedCompileReuse()
    with patch.dict(validator.validators, clear=True), cache.activate():

        def fresh(minor):
            return validator._relax_additional_properties(
                validator._get_schema_json(v4, version=4, version_minor=minor)
            )

        a, b = (validator.get_validator(4, 5, relax_add_props=True) for _ in range(2))
        assert (
            a is not b and a._schema is not b._schema and a._validator is b._validator
        )
        schema = fresh(5)
        pristine = deepcopy(schema)
        data = {"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": []}
        fn = cache.compile(schema)
        assert fn(data) is data and schema == pristine
        schema["required"].append("absent")
        modified = cache.compile(schema)
        for candidate in (modified, fastjsonschema.compile(deepcopy(schema))):
            try:
                candidate(deepcopy(data))
            except fastjsonschema.JsonSchemaValueException as exc:
                assert "absent" in str(exc)
            else:
                raise AssertionError("mutated schema was ignored")
        assert cache.compile(pristine, use_default=False) is not fn
        reordered = dict(reversed(list(pristine.items())))
        assert cache.compile(reordered) is not fn
        assert cache.compile(pristine) is fn
        assert cache.compile(fresh(4)) is not fn and cache.minor == 4
        assert cache.compile(pristine) is not fn and cache.minor == 5
        assert not plain_local_json({"$ref": "other-schema.json"})
        assert cache.misses == 3 and cache.fallbacks >= 3
    assert json_compat.fastjsonschema is before
    return {
        "valid": 2,
        "invalid": 3,
        "same_warnings_errors_and_input": True,
        "distinct_wrappers": True,
        "mutation_order_and_options_fall_back": True,
        "eviction": "v4.5 -> v4.4 -> v4.5",
        "cache_after_validation_trace": True,
    }
