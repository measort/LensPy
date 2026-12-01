"""Path-aware synchronous and sequential async interpretations."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any, cast

from ._async import AsyncAction, _AsyncApp  # pyright: ignore[reportPrivateUsage]
from ._engine import (
    ABSENT,
    Action,
    Put,
    Recipe,
    Walk,
    lookup_item,
    plain_list,
    put_item,
)
from .results import (
    Err,
    Hit,
    Invalid,
    Issue,
    Miss,
    MissingStructure,
    NonMatch,
    Ok,
    Path,
    Result,
    Segment,
    Valid,
    Validated,
    ValidationRejected,
    _issue_repr,  # pyright: ignore[reportPrivateUsage]
    _path_repr,  # pyright: ignore[reportPrivateUsage]
)

FAILED = object()


class _Abort(BaseException):
    """Unwind even an eager custom walk before it visits the next focus."""

    def __init__(self, issue: Issue) -> None:
        self.issue = issue

    def __repr__(self) -> str:
        return f"CheckedAbort({_issue_repr(self.issue)})"


def _prefix(path: Path, issue: Issue) -> Issue:
    return replace(issue, path=path + issue.path) if path else issue


class Run:
    def __init__(self, *, accumulate: bool) -> None:
        self.accumulate = accumulate
        self.issues: list[Issue] = []

    def reject(self, path: Path, *issues: Issue) -> object:
        if not issues:
            raise ValueError("checked rejection requires at least one issue")
        for issue in issues:
            error = _prefix(path, issue)
            if not self.accumulate:
                raise _Abort(error)
            self.issues.append(error)
        return FAILED

    def call(self, path: Path, fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return fn(*args)
        except ValidationRejected as error:
            return self.reject(path, *error.failures)

    def unwrap(self, path: Path, outcome: Any) -> Any:
        if outcome is FAILED:
            return FAILED
        if self.accumulate:
            if isinstance(outcome, Valid):
                return cast("Valid[object]", outcome).value
            if isinstance(outcome, Invalid):
                return self.reject(path, *outcome.errors)
            raise TypeError("validation callback must return Valid or Invalid")
        if isinstance(outcome, Ok):
            return cast("Ok[object]", outcome).value
        if isinstance(outcome, Err):
            return self.reject(path, outcome.error)
        raise TypeError("Result callback must return Ok or Err")

    def finish(self, candidate: Any) -> Result[Any] | Validated[Any]:
        if not self.accumulate:
            return Ok(candidate)
        return Invalid(tuple(self.issues)) if self.issues else Valid(candidate)

    def __repr__(self) -> str:
        return f"CheckedRun(accumulate={self.accumulate!r}, issues={len(self.issues)})"


type _Program = Callable[[Any, Path, Run], Any]


class _CheckedApp:
    """Carry a value or a failure bit; collect issues once per execution.

    The local error list keeps a left-associated lift2 fold linear. A failure
    suppresses the reconstruction associated with that applicative value.
    """

    def __init__(self, run: Run, path: Path) -> None:
        self._run = run
        self._path = path

    @staticmethod
    def pure(value: Any) -> Any:
        return value

    def map(self, fn: Action, value: Any) -> Any:
        if value is FAILED:
            return FAILED
        return self._run.call(self._path, fn, value)

    def lift2(self, fn: Put, left: Any, right: Any) -> Any:
        if left is FAILED or right is FAILED:
            return FAILED
        return self._run.call(self._path, fn, left, right)

    def __repr__(self) -> str:
        return (
            f"CheckedApplicative(path={_path_repr(self._path)}, "
            f"accumulate={self._run.accumulate!r})"
        )


class _CheckedP:
    def __init__(self, *, require_match: bool) -> None:
        self._require_match = require_match

    def __repr__(self) -> str:
        return f"CheckedP(require_match={self._require_match!r})"

    def dimap(self, before: Action, after: Action, body: _Program) -> _Program:
        def run(source: Any, path: Path, state: Run) -> Any:
            focus = state.call(path, before, source)
            if focus is FAILED:
                return FAILED
            replacement = body(focus, path, state)
            if replacement is FAILED:
                return FAILED
            return state.call(path, after, replacement)

        return run

    def first(self, body: _Program) -> _Program:
        def run(pair: Any, path: Path, state: Run) -> Any:
            replacement = body(pair[0], path, state)
            return FAILED if replacement is FAILED else (replacement, pair[1])

        return run

    def right(self, body: _Program) -> _Program:
        def run(choice: Any, path: Path, state: Run) -> Any:
            if isinstance(choice, Miss):
                if self._require_match:
                    return state.reject(path, NonMatch(()))
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                replacement = body(cast("Hit[object]", choice).value, path, state)
                return FAILED if replacement is FAILED else Hit(replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: _Program) -> _Program:
        def run(source: Any, path: Path, state: Run) -> Any:
            ordinal = 0

            def effect(value: Any) -> Any:
                nonlocal ordinal
                position = ordinal
                ordinal += 1
                return body(value, (*path, Segment("visit", position)), state)

            return state.call(path, walk, _CheckedApp(state, path), effect, source)

        return run

    def lens(
        self,
        get: Action,
        put: Put,
        body: _Program,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> _Program:
        read = get if lookup is None else lookup

        def run(source: Any, path: Path, state: Run) -> Any:
            focus_path = path if segment is None else (*path, segment)
            value = state.call(focus_path, read, source)
            if value is ABSENT:
                return state.reject(focus_path, MissingStructure(()))
            if value is FAILED:
                return FAILED
            replacement = body(value, focus_path, state)
            if replacement is FAILED:
                return FAILED
            return state.call(path, put, source, replacement)

        return run

    def _choice(
        self, match: Action, put: Put, body: _Program, segment: Segment | None
    ) -> _Program:
        def run(source: Any, path: Path, state: Run) -> Any:
            focus_path = path if segment is None else (*path, segment)
            matched = state.call(focus_path, match, source)
            if matched is FAILED:
                return FAILED
            if isinstance(matched, Miss):
                if self._require_match:
                    return state.reject(focus_path, NonMatch(()))
                return cast("Miss[object]", matched).value
            if isinstance(matched, Hit):
                replacement = body(
                    cast("Hit[object]", matched).value, focus_path, state
                )
                if replacement is FAILED:
                    return FAILED
                return state.call(path, put, source, replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def prism(
        self,
        match: Action,
        build: Action,
        body: _Program,
        *,
        segment: Segment | None = None,
    ) -> _Program:
        return self._choice(match, lambda _, value: build(value), body, segment)

    def affine(
        self, match: Action, put: Put, body: _Program, *, segment: Segment | None = None
    ) -> _Program:
        return self._choice(match, put, body, segment)

    def item(self, key: Any, body: _Program) -> _Program:
        def lookup(source: Any) -> Any:
            return lookup_item(source, key)

        return self.lens(
            lookup,
            lambda source, value: put_item(source, key, value),
            body,
            segment=Segment("key", key),
        )

    def each_list(self, body: _Program) -> _Program:
        def run(source: Any, path: Path, state: Run) -> Any:
            values = plain_list(source)
            if not values:
                return values
            updated: list[Any] = []
            failed = False
            for index, value in enumerate(values):
                replacement = body(value, (*path, Segment("index", index)), state)
                if replacement is FAILED:
                    failed = True
                else:
                    updated.append(replacement)
            return FAILED if failed else updated

        return run


def prepare_checked(
    recipe: Recipe, action: Action, *, accumulate: bool, require_match: bool
) -> Action:
    def focus(value: Any, path: Path, state: Run) -> Any:
        return state.unwrap(path, state.call(path, action, value))

    program = recipe(_CheckedP(require_match=require_match), focus)
    if not callable(program):
        raise TypeError("an optic recipe must produce a callable program")
    checked = cast(_Program, program)

    def run(source: Any) -> Any:
        state = Run(accumulate=accumulate)
        try:
            candidate = checked(source, (), state)
        except _Abort as error:
            return Err(error.issue)
        return state.finish(candidate)

    return run


type _AsyncProgram = Callable[[Any, Path, Run], Awaitable[Any]]


class _AsyncCheckedP:
    """Checked path semantics with one awaited effect at a time."""

    def __init__(self, *, require_match: bool) -> None:
        self._require_match = require_match

    def __repr__(self) -> str:
        return f"AsyncCheckedP(require_match={self._require_match!r})"

    def dimap(self, before: Action, after: Action, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            focus = state.call(path, before, source)
            if focus is FAILED:
                return FAILED
            replacement = await body(focus, path, state)
            if replacement is FAILED:
                return FAILED
            return state.call(path, after, replacement)

        return run

    def first(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(pair: Any, path: Path, state: Run) -> Any:
            replacement = await body(pair[0], path, state)
            return FAILED if replacement is FAILED else (replacement, pair[1])

        return run

    def right(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(choice: Any, path: Path, state: Run) -> Any:
            if isinstance(choice, Miss):
                if self._require_match:
                    return state.reject(path, NonMatch(()))
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                replacement = await body(cast("Hit[object]", choice).value, path, state)
                return FAILED if replacement is FAILED else Hit(replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            app = _AsyncApp()
            ordinal = 0

            async def visit(entry: tuple[int, Any]) -> Any:
                position, value = entry
                return await body(value, (*path, Segment("visit", position)), state)

            def effect(value: Any) -> Any:
                nonlocal ordinal
                pending = app.effect(visit, (ordinal, value))
                ordinal += 1
                return pending

            async def reject(issues: tuple[Issue, ...]) -> object:
                return state.reject(path, *issues)

            try:
                output = walk(app, effect, source)
            except ValidationRejected as error:
                # Earlier recorded effects precede a rejection by the walk itself.
                output = app.effect(reject, error.failures)
            return await app.run(output, _CheckedApp(state, path))

        return run

    def lens(
        self,
        get: Action,
        put: Put,
        body: _AsyncProgram,
        *,
        segment: Segment | None = None,
        lookup: Action | None = None,
    ) -> _AsyncProgram:
        read = get if lookup is None else lookup

        async def run(source: Any, path: Path, state: Run) -> Any:
            focus_path = path if segment is None else (*path, segment)
            value = state.call(focus_path, read, source)
            if value is ABSENT:
                return state.reject(focus_path, MissingStructure(()))
            if value is FAILED:
                return FAILED
            replacement = await body(value, focus_path, state)
            if replacement is FAILED:
                return FAILED
            return state.call(path, put, source, replacement)

        return run

    def _choice(
        self, match: Action, put: Put, body: _AsyncProgram, segment: Segment | None
    ) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            focus_path = path if segment is None else (*path, segment)
            matched = state.call(focus_path, match, source)
            if matched is FAILED:
                return FAILED
            if isinstance(matched, Miss):
                if self._require_match:
                    return state.reject(focus_path, NonMatch(()))
                return cast("Miss[object]", matched).value
            if isinstance(matched, Hit):
                replacement = await body(
                    cast("Hit[object]", matched).value, focus_path, state
                )
                if replacement is FAILED:
                    return FAILED
                return state.call(path, put, source, replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def prism(
        self,
        match: Action,
        build: Action,
        body: _AsyncProgram,
        *,
        segment: Segment | None = None,
    ) -> _AsyncProgram:
        return self._choice(match, lambda _, value: build(value), body, segment)

    def affine(
        self, match: Action, put: Put, body: _AsyncProgram, *, segment: Segment | None = None
    ) -> _AsyncProgram:
        return self._choice(match, put, body, segment)

    def item(self, key: Any, body: _AsyncProgram) -> _AsyncProgram:
        def lookup(source: Any) -> Any:
            return lookup_item(source, key)

        return self.lens(
            lookup,
            lambda source, value: put_item(source, key, value),
            body,
            segment=Segment("key", key),
        )

    def each_list(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: Path, state: Run) -> Any:
            values = plain_list(source)
            if not values:
                return values
            updated: list[Any] = []
            failed = False
            for index, value in enumerate(values):
                replacement = await body(value, (*path, Segment("index", index)), state)
                if replacement is FAILED:
                    failed = True
                else:
                    updated.append(replacement)
            return FAILED if failed else updated

        return run


def prepare_async_checked(
    recipe: Recipe, action: AsyncAction, *, accumulate: bool, require_match: bool
) -> AsyncAction:
    async def focus(value: Any, path: Path, state: Run) -> Any:
        try:
            outcome = await action(value)
        except ValidationRejected as error:
            return state.reject(path, *error.failures)
        return state.unwrap(path, outcome)

    program = recipe(_AsyncCheckedP(require_match=require_match), focus)
    if not callable(program):
        raise TypeError("an optic recipe must produce a callable program")
    checked = cast(_AsyncProgram, program)

    async def run(source: Any) -> Result[Any] | Validated[Any]:
        state = Run(accumulate=accumulate)
        try:
            candidate = await checked(source, (), state)
        except _Abort as error:
            return Err(error.issue)
        return state.finish(candidate)

    return run
