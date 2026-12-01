"""Path-aware synchronous and sequential async interpretations."""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any, cast

from ._async import AsyncAction, _AsyncApp  # pyright: ignore[reportPrivateUsage]
from ._engine import (
    ABSENT,
    Action,
    ProfunctorP,
    Put,
    Recipe,
    Walk,
    lookup_item,
    plain_list,
    prepare_program,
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
    ValidationFailure,
    ValidationRejected,
    _issue_repr,  # pyright: ignore[reportPrivateUsage]
    _path_repr,  # pyright: ignore[reportPrivateUsage]
)

FAILED = object()

# Static addresses are prepared Segment objects. An int here is an internal
# each_list index (never a user key), materialized only when reporting an issue.
type _Location = tuple[Segment | int, ...]


def _materialize(location: _Location) -> Path:
    if not location:
        return ()
    if len(location) == 1:
        part = location[0]
        return (Segment("index", part),) if isinstance(part, int) else (part,)
    return tuple(
        Segment("index", part) if isinstance(part, int) else part
        for part in location
    )


class _Abort(BaseException):
    """Unwind even an eager custom walk before it visits the next focus."""

    def __init__(self, issue: Issue) -> None:
        self.issue = issue

    def __repr__(self) -> str:
        return f"CheckedAbort({_issue_repr(self.issue)})"


def _prefix(path: Path, issue: Issue) -> Issue:
    if not path:
        return issue
    address = path + issue.path
    # The common frozen issue types have a fixed constructor. Retain replace
    # for extensions (including any additional dataclass fields).
    if type(issue) is ValidationFailure:
        return ValidationFailure(issue.message, address, issue.code)
    if type(issue) is MissingStructure:
        return MissingStructure(address)
    if type(issue) is NonMatch:
        return NonMatch(address)
    return replace(issue, path=address)


class Run:
    """Execution-local checked value algebra, shared by both runners and Patch."""

    __slots__ = ("accumulate", "issues")

    def __init__(self, *, accumulate: bool) -> None:
        self.accumulate = accumulate
        self.issues: list[Issue] = []

    def reject(self, location: _Location, issues: tuple[Issue, ...]) -> object:
        if not issues:
            raise ValueError("checked rejection requires at least one issue")
        path = _materialize(location)
        if not self.accumulate:
            raise _Abort(_prefix(path, issues[0]))
        if not path:
            self.issues.extend(issues)
        else:
            append = self.issues.append
            for issue in issues:
                append(_prefix(path, issue))
        return FAILED

    def call(self, path: _Location, fn: Callable[..., Any], *args: Any) -> Any:
        try:
            return fn(*args)
        except ValidationRejected as error:
            return self.reject(path, tuple(error.failures))

    def call1(self, path: _Location, fn: Action, value: Any) -> Any:
        """Unary and binary operations need no argument packing on success."""
        try:
            return fn(value)
        except ValidationRejected as error:
            return self.reject(path, tuple(error.failures))

    def call2(self, path: _Location, fn: Put, left: Any, right: Any) -> Any:
        try:
            return fn(left, right)
        except ValidationRejected as error:
            return self.reject(path, tuple(error.failures))

    def finish(self, candidate: Any) -> Result[Any] | Validated[Any]:
        if not self.accumulate:
            return Ok(candidate)
        return Invalid(tuple(self.issues)) if self.issues else Valid(candidate)

    def __repr__(self) -> str:
        return f"CheckedRun(accumulate={self.accumulate!r}, issues={len(self.issues)})"


type _Outcome = Result[Any] | Validated[Any]
type _Success = type[Ok[Any]] | type[Valid[Any]]
type _RejectOutcome = Callable[[Run, _Location, Any], Any]


def _reject_result(state: Run, path: _Location, outcome: Any) -> Any:
    if isinstance(outcome, Err):
        return state.reject(path, (outcome.error,))
    if outcome is FAILED:
        return FAILED
    raise TypeError("Result callback must return Ok or Err")


def _reject_validated(state: Run, path: _Location, outcome: Any) -> Any:
    if isinstance(outcome, Invalid):
        return state.reject(path, outcome.errors)
    if outcome is FAILED:
        return FAILED
    raise TypeError("validation callback must return Valid or Invalid")


def _checked_effect(accumulate: bool) -> tuple[_Success, _RejectOutcome]:
    """Select the outcome algebra once, independently of synchronous/async IO."""
    return (Valid, _reject_validated) if accumulate else (Ok, _reject_result)


type _Program = Callable[[Any, _Location, Run], Any]
type _AsyncProgram = Callable[[Any, _Location, Run], Awaitable[Any]]


class _CheckedApp:
    """Carry a value or a failure bit; collect issues once per execution.

    The local error list keeps a left-associated lift2 fold linear. A failure
    suppresses the reconstruction associated with that applicative value.
    """

    __slots__ = ("_run", "_path")

    def __init__(self, run: Run, path: _Location) -> None:
        self._run = run
        self._path = path

    @staticmethod
    def pure(value: Any) -> Any:
        return value

    def map(self, fn: Action, value: Any) -> Any:
        if value is FAILED:
            return FAILED
        return self._run.call1(self._path, fn, value)

    def lift2(self, fn: Put, left: Any, right: Any) -> Any:
        if left is FAILED or right is FAILED:
            return FAILED
        return self._run.call2(self._path, fn, left, right)

    def __repr__(self) -> str:
        return (
            f"CheckedApplicative(path={_path_repr(_materialize(self._path[:9]))}, "
            f"accumulate={self._run.accumulate!r})"
        )


class _CheckedAlgebra[P](ProfunctorP[P]):
    """Prepare path-bearing derived operations for either checked runner.

    Their runners differ in when the child is called/awaited, not in how
    primitive optics describe addresses or adapt a Prism's rebuild function.
    """

    __slots__ = ("_require_match",)

    def __init__(self, *, require_match: bool) -> None:
        self._require_match = require_match

    def __repr__(self) -> str:
        return f"{type(self).__name__.removeprefix('_')}(require_match={self._require_match!r})"

    @abstractmethod
    def lens(
        self, get: Action, put: Put, body: P, *,
        segment: Segment | None = None, lookup: Action | None = None,
    ) -> P: ...

    @abstractmethod
    def _choice(self, match: Action, put: Put, body: P, segment: Segment | None) -> P: ...

    def prism(
        self, match: Action, build: Action, body: P, *, segment: Segment | None = None
    ) -> P:
        return self._choice(match, lambda _, value: build(value), body, segment)

    def affine(
        self, match: Action, put: Put, body: P, *, segment: Segment | None = None
    ) -> P:
        return self._choice(match, put, body, segment)

    def item(self, key: Any, body: P) -> P:
        def lookup(source: Any) -> Any:
            return lookup_item(source, key)

        return self.lens(
            lookup,
            lambda source, value: put_item(source, key, value),
            body,
            segment=Segment("key", key),
        )

    @abstractmethod
    def each_list(self, body: P) -> P: ...


class _CheckedP(_CheckedAlgebra[_Program]):
    __slots__ = ()

    def dimap(self, before: Action, after: Action, body: _Program) -> _Program:
        call = Run.call1

        def run(source: Any, path: _Location, state: Run) -> Any:
            focus = call(state, path, before, source)
            if focus is FAILED:
                return FAILED
            replacement = body(focus, path, state)
            if replacement is FAILED:
                return FAILED
            return call(state, path, after, replacement)

        return run

    def first(self, body: _Program) -> _Program:
        def run(pair: Any, path: _Location, state: Run) -> Any:
            replacement = body(pair[0], path, state)
            return FAILED if replacement is FAILED else (replacement, pair[1])

        return run

    def right(self, body: _Program) -> _Program:
        require_match = self._require_match

        def run(choice: Any, path: _Location, state: Run) -> Any:
            if isinstance(choice, Miss):
                if require_match:
                    return state.reject(path, (NonMatch(()),))
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                replacement = body(cast("Hit[object]", choice).value, path, state)
                return FAILED if replacement is FAILED else Hit(replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: _Program) -> _Program:
        def run(source: Any, path: _Location, state: Run) -> Any:
            ordinal = 0

            def effect(value: Any) -> Any:
                nonlocal ordinal
                position = ordinal
                ordinal += 1
                return body(value, path + (Segment("visit", position),), state)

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
        suffix = () if segment is None else (segment,)
        call1, call2 = Run.call1, Run.call2

        def run(source: Any, path: _Location, state: Run) -> Any:
            focus_path = path + suffix
            value = call1(state, focus_path, read, source)
            if value is ABSENT:
                return state.reject(focus_path, (MissingStructure(()),))
            if value is FAILED:
                return FAILED
            replacement = body(value, focus_path, state)
            if replacement is FAILED:
                return FAILED
            return call2(state, path, put, source, replacement)

        return run

    def _choice(
        self, match: Action, put: Put, body: _Program, segment: Segment | None
    ) -> _Program:
        suffix = () if segment is None else (segment,)
        require_match = self._require_match
        call1, call2 = Run.call1, Run.call2

        def run(source: Any, path: _Location, state: Run) -> Any:
            focus_path = path + suffix
            matched = call1(state, focus_path, match, source)
            if matched is FAILED:
                return FAILED
            if isinstance(matched, Miss):
                if require_match:
                    return state.reject(focus_path, (NonMatch(()),))
                return cast("Miss[object]", matched).value
            if isinstance(matched, Hit):
                replacement = body(
                    cast("Hit[object]", matched).value, focus_path, state
                )
                if replacement is FAILED:
                    return FAILED
                return call2(state, path, put, source, replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def each_list(self, body: _Program) -> _Program:
        def run(source: Any, path: _Location, state: Run) -> Any:
            values = plain_list(source)
            if not values:
                return values
            updated: list[Any] = []
            failed = False
            for index, value in enumerate(values):
                replacement = body(value, path + (index,), state)
                if replacement is FAILED:
                    failed = True
                else:
                    updated.append(replacement)
            return FAILED if failed else updated

        return run


def prepare_checked(
    recipe: Recipe, action: Action, *, accumulate: bool, require_match: bool
) -> Action:
    success, reject_outcome = _checked_effect(accumulate)
    reject = Run.reject

    def focus(value: Any, path: _Location, state: Run) -> Any:
        try:
            outcome: _Outcome = action(value)
        except ValidationRejected as error:
            return reject(state, path, tuple(error.failures))
        if isinstance(outcome, success):
            return outcome.value
        return reject_outcome(state, path, outcome)

    checked = prepare_program(recipe, _CheckedP(require_match=require_match), focus)

    def run(source: Any) -> Any:
        state = Run(accumulate=accumulate)
        try:
            candidate = checked(source, (), state)
        except _Abort as error:
            return Err(error.issue)
        return state.finish(candidate)

    return run


class _AsyncCheckedP(_CheckedAlgebra[_AsyncProgram]):
    """Checked path semantics with one awaited effect at a time."""

    __slots__ = ()

    def dimap(self, before: Action, after: Action, body: _AsyncProgram) -> _AsyncProgram:
        call = Run.call1

        async def run(source: Any, path: _Location, state: Run) -> Any:
            focus = call(state, path, before, source)
            if focus is FAILED:
                return FAILED
            replacement = await body(focus, path, state)
            if replacement is FAILED:
                return FAILED
            return call(state, path, after, replacement)

        return run

    def first(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(pair: Any, path: _Location, state: Run) -> Any:
            replacement = await body(pair[0], path, state)
            return FAILED if replacement is FAILED else (replacement, pair[1])

        return run

    def right(self, body: _AsyncProgram) -> _AsyncProgram:
        require_match = self._require_match

        async def run(choice: Any, path: _Location, state: Run) -> Any:
            if isinstance(choice, Miss):
                if require_match:
                    return state.reject(path, (NonMatch(()),))
                return cast("Miss[object]", choice)
            if isinstance(choice, Hit):
                replacement = await body(cast("Hit[object]", choice).value, path, state)
                return FAILED if replacement is FAILED else Hit(replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def wander(self, walk: Walk, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: _Location, state: Run) -> Any:
            app = _AsyncApp()
            ordinal = 0

            async def visit(entry: tuple[int, Any]) -> Any:
                position, value = entry
                return await body(value, path + (Segment("visit", position),), state)

            def effect(value: Any) -> Any:
                nonlocal ordinal
                pending = app.effect(visit, (ordinal, value))
                ordinal += 1
                return pending

            async def reject(issues: tuple[Issue, ...]) -> object:
                return state.reject(path, tuple(issues))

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
        suffix = () if segment is None else (segment,)
        call1, call2 = Run.call1, Run.call2

        async def run(source: Any, path: _Location, state: Run) -> Any:
            focus_path = path + suffix
            value = call1(state, focus_path, read, source)
            if value is ABSENT:
                return state.reject(focus_path, (MissingStructure(()),))
            if value is FAILED:
                return FAILED
            replacement = await body(value, focus_path, state)
            if replacement is FAILED:
                return FAILED
            return call2(state, path, put, source, replacement)

        return run

    def _choice(
        self, match: Action, put: Put, body: _AsyncProgram, segment: Segment | None
    ) -> _AsyncProgram:
        suffix = () if segment is None else (segment,)
        require_match = self._require_match
        call1, call2 = Run.call1, Run.call2

        async def run(source: Any, path: _Location, state: Run) -> Any:
            focus_path = path + suffix
            matched = call1(state, focus_path, match, source)
            if matched is FAILED:
                return FAILED
            if isinstance(matched, Miss):
                if require_match:
                    return state.reject(focus_path, (NonMatch(()),))
                return cast("Miss[object]", matched).value
            if isinstance(matched, Hit):
                replacement = await body(
                    cast("Hit[object]", matched).value, focus_path, state
                )
                if replacement is FAILED:
                    return FAILED
                return call2(state, path, put, source, replacement)
            raise TypeError("a matcher must return Hit(focus) or Miss(target)")

        return run

    def each_list(self, body: _AsyncProgram) -> _AsyncProgram:
        async def run(source: Any, path: _Location, state: Run) -> Any:
            values = plain_list(source)
            if not values:
                return values
            updated: list[Any] = []
            failed = False
            for index, value in enumerate(values):
                replacement = await body(value, path + (index,), state)
                if replacement is FAILED:
                    failed = True
                else:
                    updated.append(replacement)
            return FAILED if failed else updated

        return run


def prepare_async_checked(
    recipe: Recipe, action: AsyncAction, *, accumulate: bool, require_match: bool
) -> AsyncAction:
    success, reject_outcome = _checked_effect(accumulate)
    reject = Run.reject

    async def focus(value: Any, path: _Location, state: Run) -> Any:
        try:
            outcome: _Outcome = await action(value)
        except ValidationRejected as error:
            return reject(state, path, tuple(error.failures))
        if isinstance(outcome, success):
            return outcome.value
        return reject_outcome(state, path, outcome)

    checked = prepare_program(recipe, _AsyncCheckedP(require_match=require_match), focus)

    async def run(source: Any) -> Result[Any] | Validated[Any]:
        state = Run(accumulate=accumulate)
        try:
            candidate = await checked(source, (), state)
        except _Abort as error:
            return Err(error.issue)
        return state.finish(candidate)

    return run
