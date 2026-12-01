"""Matching, preview, and path-aware checked update results."""

from __future__ import annotations

from collections.abc import Hashable
from dataclasses import dataclass
from typing import Literal

from ._display import safe_repr


@dataclass(frozen=True, slots=True, repr=False)
class Hit[A]:
    value: A

    def __repr__(self) -> str:
        return f"Hit({safe_repr(self.value)})"


@dataclass(frozen=True, slots=True, repr=False)
class Miss[T]:
    """An unmatched branch carrying the residual target T."""

    value: T

    def __repr__(self) -> str:
        return f"Miss({safe_repr(self.value)})"


@dataclass(frozen=True, slots=True, repr=False)
class Found[A]:
    value: A

    def __repr__(self) -> str:
        return f"Found({safe_repr(self.value)})"


@dataclass(frozen=True, slots=True, repr=False)
class Missing:
    def __repr__(self) -> str:
        return "Missing()"


type Preview[A] = Found[A] | Missing

MISSING = Missing()


class NoFocusError(LookupError):
    """A custom optic declared as a Lens failed to produce its one focus."""

    def __repr__(self) -> str:
        return f"NoFocusError({safe_repr(self.args)})"


@dataclass(frozen=True, slots=True, repr=False)
class Segment:
    """A location component, with concrete addresses distinct from labels."""

    kind: Literal["key", "index", "field", "optic", "visit", "validation"]
    value: Hashable

    def __repr__(self) -> str:
        return f"Segment({safe_repr(self.kind)}, {safe_repr(self.value)})"


type Path = tuple[Segment, ...]


def _path_repr(path: Path) -> str:
    if type(path) is not tuple:
        return safe_repr(path)
    parts = [
        repr(segment) if type(segment) is Segment else safe_repr(segment)
        for segment in path[:8]
    ]
    if len(path) > 8:
        parts.append("...")
    return "(" + ", ".join(parts) + ("," if len(parts) == 1 else "") + ")"


@dataclass(frozen=True, slots=True, repr=False)
class MissingStructure:
    """An addressed key, index, or declared field was absent."""

    path: Path

    def __repr__(self) -> str:
        return f"MissingStructure(path={_path_repr(self.path)})"


@dataclass(frozen=True, slots=True, repr=False)
class NonMatch:
    """A required Prism, affine traversal, or custom choice did not match."""

    path: Path

    def __repr__(self) -> str:
        return f"NonMatch(path={_path_repr(self.path)})"


@dataclass(frozen=True, slots=True, repr=False)
class ValidationFailure:
    """An expected domain failure; a callback supplies a relative path."""

    message: str
    path: Path = ()
    code: str = "invalid"

    def __repr__(self) -> str:
        return (
            f"ValidationFailure({safe_repr(self.message)}, "
            f"path={_path_repr(self.path)}, code={safe_repr(self.code)})"
        )


type Issue = MissingStructure | NonMatch | ValidationFailure


def _issue_repr(issue: Issue) -> str:
    if type(issue) is MissingStructure or type(issue) is NonMatch:
        return repr(issue)
    if type(issue) is ValidationFailure:
        return repr(issue)
    return safe_repr(issue)


def _issues_repr(issues: tuple[Issue, ...]) -> str:
    if type(issues) is not tuple:
        return safe_repr(issues)
    parts = [_issue_repr(issue) for issue in issues[:5]]
    if len(issues) > 5:
        parts.append("...")
    return "(" + ", ".join(parts) + ("," if len(parts) == 1 else "") + ")"


class ValidationRejected(ValueError):
    """An explicit domain rejection from code with a plain return type."""

    def __init__(self, failure: ValidationFailure, /, *more: ValidationFailure) -> None:
        super().__init__("validation rejected")
        self.failures = (failure, *more)

    def __repr__(self) -> str:
        return f"ValidationRejected({_issues_repr(self.failures)})"

    def __str__(self) -> str:
        return f"validation rejected {_issues_repr(self.failures)}"


@dataclass(frozen=True, slots=True, repr=False)
class Ok[A]:
    value: A

    def __repr__(self) -> str:
        return f"Ok({safe_repr(self.value)})"


@dataclass(frozen=True, slots=True, repr=False)
class Err:
    error: Issue

    def __repr__(self) -> str:
        return f"Err({_issue_repr(self.error)})"


type Result[A] = Ok[A] | Err


@dataclass(frozen=True, slots=True, repr=False)
class Valid[A]:
    value: A

    def __repr__(self) -> str:
        return f"Valid({safe_repr(self.value)})"


@dataclass(frozen=True, slots=True, repr=False)
class Invalid:
    errors: tuple[Issue, ...]

    def __post_init__(self) -> None:
        errors = tuple(self.errors)
        if not errors:
            raise ValueError("Invalid requires at least one issue")
        if errors is not self.errors:
            object.__setattr__(self, "errors", errors)

    def __repr__(self) -> str:
        return f"Invalid({_issues_repr(self.errors)})"


type Validated[A] = Valid[A] | Invalid
