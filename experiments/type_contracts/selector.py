"""Optional companion descriptors for model owners who want named field access."""

from dataclasses import dataclass
from typing import overload

from lenspy import Field


@dataclass(frozen=True, slots=True)
class View[S]:
    source: S


@dataclass(frozen=True, slots=True)
class Selector[S, A]:
    token: Field[S, A]

    @overload
    def __get__(self, instance: None, owner: type[View[S]]) -> Field[S, A]: ...

    @overload
    def __get__(self, instance: View[S], owner: type[View[S]]) -> A: ...

    def __get__(self, instance: View[S] | None, owner: type[View[S]]) -> Field[S, A] | A:
        if instance is None:
            return self.token
        return self.token.get(instance.source)
