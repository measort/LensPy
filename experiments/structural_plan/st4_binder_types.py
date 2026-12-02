"""Static witnesses; strict mypy rejects each unused negative expectation below."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import assert_type

from lenspy import Hit, Miss, Update, each_list
from lenspy._engine import FastP
from st4_binder import (
    Binder,
    BinderP,
    Identity,
    focus,
    prepare_binder,
    trusted_each_list,
    trusted_lens,
)


@dataclass
class Box[A]:
    data: A


def read(source: Box[list[int]]) -> list[int]:
    return source.data


def write(source: Box[list[int]], data: list[str]) -> tuple[str, ...]:
    return tuple(data)


def indexed_primitives() -> None:
    # Leaf indices remain int -> str even as the inner arrow becomes bytes -> float.
    p = BinderP[int, str](FastP())
    seed: Binder[int, str, int, str] = focus
    inner = p.dimap(len_bytes, size_text, seed)
    assert_type(inner(str), Callable[[bytes], float])
    assert_type(p.first(inner)(str)((b"abc", True)), tuple[float, bool])
    first_run = p.first(inner)(str)
    assert_type(first_run((b"abc", 42.0j)), tuple[float, complex])
    choice: Hit[bytes] | Miss[list[int]] = choose(b"abc")
    # Specify the residual's type even if the narrowed runtime branch is Hit.
    assert_type(p.right(inner)(str)(choice), Hit[float] | Miss[list[int]])
    assert_type(p.wander(walk_bytes, inner)(str), Callable[[Box[bytes]], list[float]])
    assert_type(p.each_list(inner)(str), Callable[[list[bytes]], list[float]])
    assert_type(p.prism(choose, wrap_float, inner)(str), Callable[[bytes], list[int]])
    listed = p.each_list(seed)
    assert_type(
        p.lens(read, write, listed)(str), Callable[[Box[list[int]]], tuple[str, ...]]
    )
    mono = p.dimap(len_bytes, str.encode, seed)
    assert_type(
        p.item("data", mono)(str), Callable[[dict[str, bytes]], dict[str, bytes]]
    )

    inner(abs)  # type: ignore[arg-type]
    inner(str)("wrong source")  # type: ignore[arg-type]
    p.first(inner)(str)((3, True))  # type: ignore[arg-type]
    p.right(inner)(str)(Hit(3))  # type: ignore[arg-type]
    p.wander(walk_text, inner)  # type: ignore[misc]
    p.item("data", seed)  # type: ignore[misc]
    p.dimap(len_bytes, len_bytes, seed)  # type: ignore[misc]


def len_bytes(data: bytes) -> int:
    return len(data)


def size_text(data: str) -> float:
    return float(len(data))


def choose(data: bytes) -> Hit[bytes] | Miss[list[int]]:
    return Hit(data)


def wrap_float(data: float) -> list[int]:
    return [int(data)]


def walk_bytes(
    app: Identity, effect: Callable[[bytes], float], source: Box[bytes]
) -> list[float]:
    return app.map(lambda x: [x], effect(source.data))


def walk_text(
    app: Identity, effect: Callable[[str], float], source: Box[str]
) -> list[float]:
    return app.map(lambda x: [x], effect(source.data))


def public_composition() -> None:
    outer = trusted_lens(read, write, name="box")
    optic = outer >> trusted_each_list(int, str)
    prepared = prepare_binder(optic)
    assert_type(prepared.bind(str), Update[Box[list[int]], tuple[str, ...]])
    assert_type(prepared.bind(str)(Box([1])), tuple[str, ...])
    prepared.bind(hex)(Box(["wrong"]))  # type: ignore[list-item]
    prepared.bind(size_text)  # type: ignore[arg-type]
    outer >> trusted_each_list(str, int)  # type: ignore[arg-type]


def mutate_empty_result(indexed: bool) -> tuple[list[int], list[str]]:
    """Both checked paths preserve the same empty mutable list across types."""
    source: list[int] = []
    if indexed:
        update = prepare_binder(trusted_each_list(int, str)).bind(str)
    else:
        update = each_list(int, str).modify(str, backend="fast")
    target = assert_type(update(source), list[str])
    target.append("inserted after execution")
    assert_type(source[0], int)
    return source, target
