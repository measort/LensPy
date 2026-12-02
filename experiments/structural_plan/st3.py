"""Callback-independent preparation for sequential LensPy item/each_list updates."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from functools import partial
from typing import Any

from lenspy import Update
from lenspy._display import callable_name
from lenspy._engine import plain_dict, plain_list


type Path = tuple[str | None, ...]  # None is each_list; item keys are exact strings.
type Callback = Callable[[Any], Any]
type Walker = Callable[[Callback, Any], Any]


class _PathAlgebra:
    def item(self, key: str, tail: Path) -> Path:
        if type(key) is not str:
            raise ValueError("ST-3 supports only exact string item keys")
        return (key, *tail)

    def each_list(self, tail: Path) -> Path:
        return (None, *tail)

    def __getattr__(self, primitive: str):
        raise ValueError(f"unsupported ST-3 recipe primitive: {primitive}")


def _apply(callback, source):
    return callback(source)


def _item_walker(key, inner):
    def visit(callback, source):
        mapping = plain_dict(source)
        replacement = inner(callback, mapping[key])
        result = mapping.copy()
        result[key] = replacement
        return result

    return visit


def _each_walker(inner):
    def visit(callback, source):
        values = plain_list(source)
        return [inner(callback, value) for value in values] if values else values

    return visit


def _closure_walker(path: Path) -> Walker:
    inner = _apply
    for step in reversed(path):
        inner = _each_walker(inner) if step is None else _item_walker(step, inner)
    return inner


def _compile_shape(is_each: tuple[bool, ...]) -> Callable[[Path], Walker]:
    """Emit one straight-line mapping block per run between list traversals.

    Each list comprehension calls the next block (or the callback at the
    leaf). Keys are captured as data when a path instantiates the template.
    """
    lines = ["def bind_keys(path):"]
    for index, each in enumerate(is_each):
        if not each:
            lines.append(f"    key_{index} = path[{index}]")

    starts = [0, *(i + 1 for i, each in enumerate(is_each[:-1]) if each)]
    for start in reversed(starts):
        lines.append(f"    def visit_{start}(callback, source):")
        value = "source"
        mappings = []
        for index in range(start, len(is_each)):
            if is_each[index]:
                lines.append(f"        values = plain_list({value})")
                at_leaf = index + 1 == len(is_each)
                call = "callback(v)" if at_leaf else f"visit_{index + 1}(callback, v)"
                lines.append(
                    f"        result = [{call} for v in values] if values else values"
                )
                break
            lines.append(f"        mapping_{index} = plain_dict({value})")
            value = f"mapping_{index}[key_{index}]"
            mappings.append(index)
        else:
            lines.append(f"        result = callback({value})")

        for index in reversed(mappings):
            lines.extend(
                [
                    f"        rebuilt = mapping_{index}.copy()",
                    f"        rebuilt[key_{index}] = result",
                    "        result = rebuilt",
                ]
            )
        lines.append("        return result")
    lines.append("    return visit_0")
    namespace = {"plain_dict": plain_dict, "plain_list": plain_list}
    exec(compile("\n".join(lines), "<st3-item-each>", "exec"), namespace)
    return namespace.pop("bind_keys")


@dataclass(frozen=True, slots=True)
class PreparedFamily:
    stages: tuple[tuple[Walker, str], ...]

    def bind(self, callbacks: Iterable[Callback]) -> Update:
        callbacks = tuple(callbacks)
        if len(callbacks) != len(self.stages):
            raise ValueError("supply one callback per optic")
        updates = (
            Update(
                partial(walk, callback),
                f"{description}, modify={callable_name(callback)}",
            )
            for (walk, description), callback in zip(
                self.stages, callbacks, strict=True
            )
        )
        result = next(updates)
        for update in updates:
            result = result.then(update)
        return result


def prepare_family(optics: Iterable[Any], *, specialize: bool = True) -> PreparedFamily:
    """Interpret an ordered family of built-in optics once, before binding callbacks.

    Uses private recipes in this isolated experiment. The supported domain is
    compositions of item(str, ...) and each_list(...), with no purity promise.
    """
    algebra = _PathAlgebra()
    templates = {}
    walkers = {}
    stages = []
    for optic in optics:
        path = optic._recipe(algebra, ())
        if not path:
            raise ValueError("an ST-3 optic needs at least one structural step")
        if path not in walkers:
            if specialize:
                shape = tuple(step is None for step in path)
                if shape not in templates:
                    templates[shape] = _compile_shape(shape)
                walkers[path] = templates[shape](path)
            else:
                walkers[path] = _closure_walker(path)
        stages.append((walkers[path], optic._description.render()))
    if not stages:
        raise ValueError("a family needs at least one optic")
    return PreparedFamily(tuple(stages))
