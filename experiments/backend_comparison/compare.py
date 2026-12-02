"""Compare reusable JSON codecs on the same dataclass and UTF-8 wire format."""

import argparse
import json
import platform
import statistics
import sys
import tracemalloc
from collections.abc import Callable
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from random import Random
from time import perf_counter_ns
from typing import Annotated

import msgspec
from cattrs import GenConverter
from pydantic import Field, TypeAdapter, ValidationError
from typing_inspection.introspection import AnnotationSource, inspect_annotation


@dataclass
class Payload:
    label: str | None
    values: list[int]


@dataclass(frozen=True)
class Codec[T]:
    decode: Callable[[bytes], T]
    encode: Callable[[T], bytes]


def pydantic_codec() -> Codec[Payload]:
    adapter = TypeAdapter(Payload)
    return Codec(adapter.validate_json, adapter.dump_json)


def msgspec_codec() -> Codec[Payload]:
    decoder = msgspec.json.Decoder(Payload)
    encoder = msgspec.json.Encoder()
    return Codec(decoder.decode, encoder.encode)


def cattrs_codec() -> Codec[Payload]:
    converter = GenConverter()
    structure = converter.get_structure_hook(Payload)
    unstructure = converter.get_unstructure_hook(Payload)

    def decode(wire: bytes) -> Payload:
        return structure(json.loads(wire), Payload)

    def encode(value: Payload) -> bytes:
        return json.dumps(unstructure(value), separators=(",", ":")).encode()

    return Codec(decode, encode)


FACTORIES = {"pydantic": pydantic_codec, "msgspec": msgspec_codec, "cattrs_json": cattrs_codec}
VALUE = Payload(None, list(range(32)))
WIRE = json.dumps(vars(VALUE), separators=(",", ":")).encode()
type Positive = Annotated[int, Field(gt=0)]


def contracts() -> dict:
    # Eager expansion is an explicit registration-time choice. Metadata can
    # affect validation and must reach the backend that owns it.
    annotation = inspect_annotation(Positive, annotation_source=AnnotationSource.BARE,
                                    unpack_type_aliases="eager")
    assert annotation.type is int and len(annotation.metadata) == 1
    try:
        TypeAdapter(Positive).validate_python(-1)
    except ValidationError:
        pass
    else:
        raise AssertionError("Pydantic must enforce the Annotated bound")
    assert TypeAdapter(annotation.type).validate_python(-1) == -1
    probes = {
        "numeric_string": b'{"label":null,"values":["1"]}',
        "boolean_as_int": b'{"label":null,"values":[true]}',
        "missing_values": b'{"label":null}',
        "extra_key": b'{"label":null,"values":[],"unused":1}',
        "invalid_json": b'{',
    }
    matrix = {}
    for name, build in FACTORIES.items():
        codec = build()
        assert codec.decode(WIRE) == VALUE
        assert json.loads(codec.encode(VALUE)) == json.loads(WIRE)
        assert codec.decode(codec.encode(Payload("café", []))) == Payload("café", [])
        results = {}
        for case, wire in probes.items():
            try:
                results[case] = {"accepted": vars(codec.decode(wire))}
            except Exception as error:
                results[case] = {"rejected": type(error).__name__}
        assert "rejected" in results["invalid_json"] and "rejected" in results["missing_values"]
        assert results["extra_key"] == {"accepted": {"label": None, "values": []}}
        for case in ("numeric_string", "boolean_as_int"):
            if name == "msgspec":
                assert "rejected" in results[case]
            else:
                assert results[case] == {"accepted": {"label": None, "values": [1]}}
        matrix[name] = results
    return matrix


def benchmark() -> dict:
    matrix = contracts()
    cases = {}
    for name, build in FACTORIES.items():
        codec = build()
        cases[name] = {
            "prepare": (build, 15),
            "one_shot_decode": (lambda build=build: build().decode(WIRE), 15),
            "hot_decode": (lambda codec=codec: codec.decode(WIRE), 1000),
            "hot_encode": (lambda codec=codec: codec.encode(VALUE), 1000),
        }
    timings = {name: {} for name in cases}
    order = [(name, phase) for name in cases for phase in cases[name]]
    rng = Random(747)
    for _ in range(9):
        rng.shuffle(order)
        for name, phase in order:
            operation, count = cases[name][phase]
            start = perf_counter_ns()
            for _ in range(count):
                operation()
            elapsed = perf_counter_ns() - start
            timings[name].setdefault(phase, []).append(elapsed / count)
    peaks = {}
    for name, phases in cases.items():
        peaks[name] = {}
        for phase, (operation, _) in phases.items():
            tracemalloc.start()
            operation()
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()
            peaks[name][phase] = peak
    return {
        "python": sys.version, "platform": platform.platform(),
        "packages": {p: version(p) for p in ("pydantic", "pydantic-core", "cattrs", "attrs",
                                             "msgspec", "typing-inspection", "typing-extensions")},
        "wire": WIRE.decode(), "input_contracts": matrix,
        "samples_ns_per_call": timings,
        "iterations_per_sample": {phase: n for phase, (_, n) in next(iter(cases.values())).items()},
        "order": "nine rounds; shuffled each round with Random(747); process and schema classes warmed",
        "median_ns": {name: {p: statistics.median(s) for p, s in phases.items()}
                      for name, phases in timings.items()},
        "tracemalloc_peak_bytes_one_call": peaks,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.output:
        args.output.write_text(json.dumps(benchmark(), indent=2) + "\n", encoding="utf-8", newline="\n")
    else:
        print(json.dumps(contracts(), indent=2))
