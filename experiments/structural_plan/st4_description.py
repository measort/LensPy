"""Description-cache placements for controlled, left-associated display trees."""

from __future__ import annotations

import sys
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "src"))

from lenspy._display import Description
from lenspy.optics import _Writable


_UNSTABLE = object()
LABELS = tuple(f"item('field_{i}')" for i in range(128))
POLICIES = ("uncached", "optic", "node", "eager", "lru")


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class LazyNode(Description):
    """Cache the canonical limit on trees made entirely of these exact nodes."""

    _memo: object = field(default=None, init=False, repr=False, compare=False)

    def __post_init__(self):
        # An arbitrary Description subclass may have active attribute reads.
        # Propagate that boundary at construction, keeping then() O(1).
        for child in (self.left, self.right):
            if child is not None and (
                type(child) is not LazyNode or child._memo is _UNSTABLE
            ):
                object.__setattr__(self, "_memo", _UNSTABLE)
                break

    def then(self, other):
        return LazyNode(left=self, right=other)

    def render(self, limit=16):
        if (
            type(limit) is not int
            or limit != 16
            or type(self) is not LazyNode
            or self._memo is _UNSTABLE
        ):
            return Description.render(self, limit)
        text = self._memo
        if text is None:
            text = Description.render(self)
            object.__setattr__(self, "_memo", text)
        return text


@dataclass(frozen=True, slots=True, eq=False, repr=False)
class _EagerNode(Description):
    """Plain-label benchmark only: first render is charged to every constructor."""

    _text: str = field(init=False, repr=False, compare=False)

    def __post_init__(self):
        object.__setattr__(self, "_text", Description.render(self))

    def then(self, other):
        return _EagerNode(left=self, right=other)

    def render(self, limit=16):
        if type(limit) is int and limit == 16:
            return self._text
        return Description.render(self, limit)


@lru_cache(maxsize=128)
def _render_known_tree(root):
    # Called only by the synthetic LRU lane with exact immutable tree nodes.
    return root.render()


@dataclass(frozen=True, slots=True)
class Owner:
    _description: Description

    def render(self):
        return self._description.render()


@dataclass(frozen=True, slots=True)
class _OpticOwner(Owner):
    # Execute PR #10's actual read/store method; only model its display slots.
    _rendered_description: str | None = field(default=None, init=False)
    render = _Writable._render_description


class _LruOwner(Owner):
    __slots__ = ()

    def render(self):
        return _render_known_tree(self._description)


def build(policy, depth):
    """Each leaf uses the same pre-existing label in every policy."""
    node = {"node": LazyNode, "eager": _EagerNode}.get(policy, Description)
    owner = {"optic": _OpticOwner, "lru": _LruOwner}.get(policy, Owner)
    root = node(LABELS[0])
    for i in range(1, depth):
        root = root.then(node(LABELS[i]))
    return owner(root)
