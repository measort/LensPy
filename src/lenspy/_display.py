"""Bounded descriptions that do not call user-defined repr implementations."""

from __future__ import annotations

from dataclasses import dataclass
from functools import partial
from types import BuiltinFunctionType, FunctionType, MethodDescriptorType, MethodType
from typing import cast


OPERATION_DESCRIPTION_LIMIT = 2048
_DESCRIPTION_LIMIT = 16


def _plain_string(value: object, *, limit: int = 120) -> str | None:
    """Read bounded builtin string storage, bypassing every subclass hook.

    Slice through the builtin descriptor before any comparison, formatting or
    length operation.  Besides returning an exact str, this avoids copying an
    arbitrarily large metadata string merely to truncate it afterwards.
    """
    if issubclass(type(value), str):
        value = cast(str, value)
        if str.__len__(value) > limit:
            return str.__getitem__(value, slice(0, limit - 3)) + "..."
        return str.__getitem__(value, slice(None))
    return None


def operation_description(value: str) -> str:
    """Own a passive, bounded description even for direct operation creation."""
    description = _plain_string(value, limit=OPERATION_DESCRIPTION_LIMIT)
    if description is None:
        raise TypeError("operation description must be a string")
    return description


def _qualified_name(module: str | None, name: str) -> str:
    """Bound metadata before joining it, keeping ordinary names unchanged."""
    if module is not None and module != "builtins":
        length = len(module) + len(name) + 1
        text = f"{module[:120]}.{name[:120]}"
    else:
        length = len(name)
        text = name[:120]
    return text if length <= 120 else text[:117] + "..."


def type_name(cls: type[object]) -> str:
    """Use the built-in descriptors directly to bypass custom metaclasses."""
    name = _plain_string(type.__dict__["__qualname__"].__get__(cls))
    module = _plain_string(type.__dict__["__module__"].__get__(cls))
    if name is None:
        name = "object"
    return _qualified_name(module, name)


def safe_repr(value: object, *, depth: int = 2, limit: int = 5) -> str:
    """Preview exact builtins; describe arbitrary objects only by their type.

    This intentionally avoids user __repr__, iterator consumption, properties
    and recursive inspection of application objects. Container previews are
    bounded even for cyclic builtin containers.
    """
    cls = type(value)
    if value is None:
        return "None"
    if cls is int:
        assert isinstance(value, int)
        bits = value.bit_length()
        return f"<int bits={bits}>" if bits > 256 else repr(value)
    if cls is bool or cls is float or cls is complex:
        return repr(value)
    if cls is str or cls is bytes:
        assert isinstance(value, (str, bytes))
        # Bound the input before escaping, rather than allocating a huge repr
        # and only truncating the completed string.
        text = repr(value[:80])
        if len(value) > 80:
            text += "..."
        return text if len(text) <= 96 else text[:93] + "..."
    if cls is list or cls is tuple:
        if depth <= 0:
            return "[...]" if cls is list else "(...)"
        # Exact type guards above exclude custom iteration/indexing overrides.
        sequence = cast(list[object] | tuple[object, ...], value)
        values = [safe_repr(x, depth=depth - 1, limit=limit) for x in sequence[:limit]]
        if len(sequence) > limit:
            values.append("...")
        text = ", ".join(values)
        if cls is list:
            return "[" + text + "]"
        return "(" + text + ("," if len(sequence) == 1 else "") + ")"
    if cls is dict:
        if depth <= 0:
            return "{...}"
        mapping = cast(dict[object, object], value)
        items: list[str] = []
        for index, (key, item) in enumerate(mapping.items()):
            if index >= limit:
                items.append("...")
                break
            items.append(
                f"{safe_repr(key, depth=depth - 1, limit=limit)}: "
                f"{safe_repr(item, depth=depth - 1, limit=limit)}"
            )
        return "{" + ", ".join(items) + "}"
    return f"<{type_name(cls)}>"


def callable_name(fn: object, *, _remaining: int = 8) -> str:
    """Describe a callable without invoking it or its custom repr."""
    if _remaining == 0:
        return "..."
    cls = type(fn)
    if issubclass(cls, type):
        # isinstance(fn, type) may consult a user-defined fn.__class__.
        return type_name(cast(type[object], fn))
    if cls is MethodType:
        return callable_name(cast(MethodType, fn).__func__, _remaining=_remaining - 1)
    if cls is FunctionType or cls is BuiltinFunctionType or cls is MethodDescriptorType:
        fallback = type_name(cls)
        module = _plain_string(getattr(fn, "__module__", None))
        name = _plain_string(getattr(fn, "__qualname__", None))
        if name is None:
            name = fallback
        return _qualified_name(module, name)
    if cls is partial:
        assert isinstance(fn, partial)
        return f"partial({callable_name(fn.func, _remaining=_remaining - 1)})"
    return type_name(cls)


@dataclass(frozen=True, slots=True, repr=False, eq=False)
class Description:
    """A persistent description tree; appending a composition takes O(1)."""

    label: str | None = None
    left: Description | None = None
    right: Description | None = None

    def then(self, other: Description) -> Description:
        return Description(left=self, right=other)

    def render(self, limit: int = _DESCRIPTION_LIMIT) -> str:
        pending: list[Description] = [self]
        parts: list[str] = []
        while pending and len(parts) < limit:
            node = pending.pop()
            if node.label is not None:
                label = _plain_string(node.label)
                if label is None:
                    raise TypeError("description label must be a string")
                parts.append(label)
            else:
                if node.right is not None:
                    pending.append(node.right)
                if node.left is not None:
                    pending.append(node.left)
        if pending:
            parts.append("...")
        return " >> ".join(parts)

    def __repr__(self) -> str:
        return f"Description({self.render()})"


def _passive_default_prefix(description: Description) -> bool:
    """Can the default render read only frozen nodes and exact string labels?"""
    pending = [description]
    labels = 0
    while pending and labels < _DESCRIPTION_LIMIT:
        node = pending.pop()
        if type(node) is not Description:
            return False
        if node.label is None:
            if node.right is not None:
                pending.append(node.right)
            if node.left is not None:
                pending.append(node.left)
        else:
            if type(node.label) is not str:
                return False
            labels += 1
    return True
