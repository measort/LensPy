"""Static contracts: checked with mypy --strict, not executed as a test."""

import asyncio
from collections.abc import Awaitable, Callable, Coroutine
from dataclasses import dataclass, replace
from typing import Any
from typing import assert_type

from pydantic import BaseModel

from lenspy import (
    AsyncEdit,
    AsyncUpdate,
    CheckedUpdate,
    Edit,
    Err,
    Field,
    Found,
    Getter,
    Hit,
    Miss,
    Missing,
    Ok,
    PAffineTraversal,
    Patch,
    PLens,
    PPrism,
    PTraversal,
    Read,
    Result,
    Update,
    Valid,
    Validated,
    ValidationFailure,
    affine,
    at_index,
    dataclass_field,
    each_list,
    edit,
    edit_with,
    edit_with_async,
    field,
    item,
    lens,
    patch,
    patch_async,
    prism,
)
from lenspy.pydantic import pydantic_field


@dataclass(frozen=True)
class Person:
    age: int
    scores: list[int]


def get_age(source: Person) -> int:
    return source.age


def put_age(source: Person, value: int) -> Person:
    return replace(source, age=value)


def get_scores(source: Person) -> list[int]:
    return source.scores


def put_scores(source: Person, values: list[int]) -> Person:
    return replace(source, scores=values)


def match_positive(value: int) -> Hit[int] | Miss[int]:
    return Hit(value) if value > 0 else Miss(value)


def identity(value: int) -> int:
    return value


def replace_number(source: int, replacement: int) -> int:
    return replacement


def match_person(person: Person) -> Hit[Person] | Miss[Person]:
    return Hit(person) if person.age > 0 else Miss(person)


def keep_person(person: Person) -> Person:
    return person


age = lens(get_age, put_age, name="Person.age")
scores = lens(get_scores, put_scores, name="Person.scores")
positive = prism(match_positive, identity, name="positive")
optional = affine(match_positive, replace_number, name="optional")
positive_person = prism(match_person, keep_person, name="positive-person")
numbers = each_list(int)
converted = each_list(int, str)
person = Person(21, [1, 2, 3])

assert_type(age, PLens[Person, Person, int, int])
assert_type(age.view(person), int)
assert_type(age.modify(lambda value: value + 1), Update[Person, Person])
assert_type(age.set(30), Update[Person, Person])
assert_type(age.reader(), Read[Person, int])
assert_type(age.collector(), Read[Person, list[int]])
assert_type(age.previewer(), Read[Person, Found[int] | Missing])
assert_type(age.bind(person).view(), int)
assert_type(age.bind(person).set(30), Person)
assert_type(age.select(str), Getter[Person, str])

assert_type(positive, PPrism[int, int, int, int])
assert_type(positive.review(3), int)
assert_type(positive >> positive, PPrism[int, int, int, int])
assert_type(age.then(positive), PAffineTraversal[Person, Person, int, int])
assert_type(positive_person >> age, PAffineTraversal[Person, Person, int, int])
assert_type(age >> optional, PAffineTraversal[Person, Person, int, int])
assert_type(optional >> positive, PAffineTraversal[int, int, int, int])

assert_type(numbers, PTraversal[list[int], list[int], int, int])
assert_type(scores >> numbers, PTraversal[Person, Person, int, int])
assert_type(numbers >> positive, PTraversal[list[int], list[int], int, int])
assert_type(converted, PTraversal[list[int], list[str], int, str])
assert_type(converted.modify(str), Update[list[int], list[str]])
assert_type(converted.modify(str)([1, 2]), list[str])
assert_type(item("age", int), PLens[dict[str, int], dict[str, int], int, int])

age_token = Field("Person.age", get_age, put_age)
assert_type(age_token, Field[Person, int])
assert_type(field(age_token), PLens[Person, Person, int, int])
assert_type(dataclass_field(Person, "age", int), Field[Person, int])


def get_first(source: tuple[int, str]) -> int:
    return source[0]


def put_first(source: tuple[int, str], value: float) -> tuple[float, str]:
    return value, source[1]


first = lens(get_first, put_first, name="first")
assert_type(first, PLens[tuple[int, str], tuple[float, str], int, float])
assert_type(first.modify(float)((1, "keep")), tuple[float, str])


def checked_string(value: int) -> Result[str]:
    return Ok(str(value)) if value else Err(ValidationFailure("expected nonzero"))


assert_type(
    converted.modify_result(checked_string), CheckedUpdate[list[int], Result[list[str]]]
)
assert_type(converted.modify_result(checked_string)([2]), Result[list[str]])
assert_type(
    converted.modify_validated(lambda value: Valid(str(value)), require_match=True),
    CheckedUpdate[list[int], Validated[list[str]]],
)
assert_type(
    first.modify_result(lambda value: Ok(float(value)))((1, "keep")),
    Result[tuple[float, str]],
)
assert_type(at_index(0, int), PLens[list[int], list[int], int, int])
assert_type((scores >> at_index(1, int)).modify_result(Ok)(person), Result[Person])

dataclass_age = field(dataclass_field(Person, "age", int))
assert_type(edit(dataclass_age, 12), Edit[Person])
assert_type(
    edit_with(item("score", int), lambda score: score + 1), Edit[dict[str, int]]
)


def final_candidate(candidate: Person) -> Validated[Person]:
    return Valid(candidate)


typed_patch = patch(edit(dataclass_age, 12), validate=final_candidate)
assert_type(typed_patch, Patch[Person])
assert_type(typed_patch(person), Validated[Person])


class Roster(BaseModel):
    scores: list[int]


roster_scores = pydantic_field(Roster, "scores", list[int])
assert_type(roster_scores, Field[Roster, list[int]])
assert_type(edit(field(roster_scores) >> at_index(0, int), 1), Edit[Roster])
assert_type(
    patch(
        edit(field(roster_scores) >> at_index(0, int), 1),
        edit(field(roster_scores) >> at_index(1, int), 2),
    ),
    Patch[Roster],
)


async def increment_async(value: int) -> int:
    return value + 1


async def stringify_async(value: int) -> str:
    return str(value)


async def read_age_async(value: Person) -> str:
    return str(value.age)


def increment_future(value: int) -> asyncio.Future[int]:
    result: asyncio.Future[int] = asyncio.get_running_loop().create_future()
    result.set_result(value + 1)
    return result


async def check_string_async(value: int) -> Result[str]:
    return checked_string(value)


def validate_string_future(value: int) -> asyncio.Future[Validated[str]]:
    result: asyncio.Future[Validated[str]] = asyncio.get_running_loop().create_future()
    result.set_result(Valid(str(value)))
    return result


async def check_first_async(value: int) -> Ok[float]:
    return Ok(float(value))


async def check_age_async(value: int) -> Result[int]:
    return Ok(value + 1)


async def validate_age_async(value: int) -> Validated[int]:
    return Valid(value + 1)


async def final_candidate_async(candidate: Person) -> Validated[Person]:
    return Valid(candidate)


async_edit = edit_with_async(dataclass_age, increment_async)
assert_type(async_edit, AsyncEdit[Person])
assert_type(edit_with_async(item("n", int), increment_future), AsyncEdit[dict[str, int]])
async_batch = patch_async(async_edit, validate=final_candidate)
assert_type(async_batch, AsyncUpdate[Person, Validated[Person]])
assert_type(async_batch.compile(), AsyncUpdate[Person, Validated[Person]])
assert_type(patch_async(async_edit, validate_async=final_candidate_async), AsyncUpdate[Person, Validated[Person]])
assert_type(patch_async(edit(dataclass_age, 12)), AsyncUpdate[Person, Validated[Person]])
mixed_batch = patch_async(
    edit(item("a", int), 5), edit_with_async(item("b", int), increment_future)
)
assert_type(mixed_batch, AsyncUpdate[dict[str, int], Validated[dict[str, int]]])
assert_type(mixed_batch.then(lambda outcome: isinstance(outcome, Valid)), AsyncUpdate[dict[str, int], bool])
assert_type(
    edit_with_async(field(roster_scores) >> at_index(0, int), increment_async),
    AsyncEdit[Roster],
)


async_age = age.modify_async(increment_async)
async_texts = converted.modify_async(stringify_async)
async_result = converted.modify_result_async(check_string_async)
async_validated = converted.modify_validated_async(validate_string_future, require_match=True)
assert_type(async_result, AsyncUpdate[list[int], Result[list[str]]])
assert_type(async_validated, AsyncUpdate[list[int], Validated[list[str]]])
assert_type(async_result.compile(), AsyncUpdate[list[int], Result[list[str]]])
assert_type(first.modify_result_async(check_first_async), AsyncUpdate[tuple[int, str], Result[tuple[float, str]]])
assert_type(async_result.then(lambda result: isinstance(result, Ok)), AsyncUpdate[list[int], bool])
assert_type(async_age, AsyncUpdate[Person, Person])
assert_type(async_texts, AsyncUpdate[list[int], list[str]])
assert_type(async_age.compile(), AsyncUpdate[Person, Person])
assert_type(async_age.then(age.reader()), AsyncUpdate[Person, int])
assert_type(async_age.then_async(read_age_async), AsyncUpdate[Person, str])
assert_type(age.modify_async(increment_future), AsyncUpdate[Person, Person])
assert_type(positive.modify_async(increment_async), AsyncUpdate[int, int])
assert_type(optional.modify_async(increment_async), AsyncUpdate[int, int])
# Check assignability: checkers spell the native coroutine implementation
# differently (Coroutine versus CoroutineType), but both retain list[str].
pending: Coroutine[Any, Any, list[str]] = async_texts([1, 2])
pending.close()

# Ordinary callable interoperability retains the result type.
async_callable: Callable[[list[int]], Awaitable[list[str]]] = async_texts


def get_payload(source: tuple[list[int], str]) -> list[int]:
    return source[0]


def put_payload(source: tuple[list[int], str], value: list[str]) -> tuple[list[str], str]:
    return value, source[1]


payload = lens(get_payload, put_payload, name="payload") >> converted
assert_type(payload, PTraversal[tuple[list[int], str], tuple[list[str], str], int, str])
assert_type(payload.modify(str), Update[tuple[list[int], str], tuple[list[str], str]])
assert_type(payload.modify_result(checked_string), CheckedUpdate[tuple[list[int], str], Result[tuple[list[str], str]]])
assert_type(payload.modify_validated(lambda value: Valid(str(value))), CheckedUpdate[tuple[list[int], str], Validated[tuple[list[str], str]]])
assert_type(payload.modify_async(stringify_async), AsyncUpdate[tuple[list[int], str], tuple[list[str], str]])
assert_type(payload.modify_result_async(check_string_async), AsyncUpdate[tuple[list[int], str], Result[tuple[list[str], str]]])
assert_type(payload.modify_validated_async(validate_string_future), AsyncUpdate[tuple[list[int], str], Validated[tuple[list[str], str]]])


async def async_contracts() -> None:
    assert_type(await async_batch(person), Validated[Person])
    assert_type(await mixed_batch({"a": 1, "b": 2}), Validated[dict[str, int]])
    batch_task = asyncio.create_task(async_batch(person))
    assert_type(batch_task, asyncio.Task[Validated[Person]])
    assert_type(await batch_task, Validated[Person])
    assert_type(await async_age(person), Person)
    assert_type(await async_texts([1, 2]), list[str])
    assert_type(await age.bind(person).modify_async(increment_async), Person)
    assert_type(
        await age.bind(person).modify_result_async(check_age_async),
        Result[Person],
    )
    assert_type(
        await age.bind(person).modify_validated_async(validate_age_async),
        Validated[Person],
    )
    assert_type(await async_age.then_async(read_age_async)(person), str)
    task = asyncio.create_task(async_texts([1, 2]))
    assert_type(task, asyncio.Task[list[str]])
    assert_type(await task, list[str])
    assert_type(await async_result([1, 2]), Result[list[str]])
    assert_type(await async_validated([1, 2]), Validated[list[str]])
    checked_task = asyncio.create_task(async_validated([1, 2]))
    assert_type(checked_task, asyncio.Task[Validated[list[str]]])
    assert_type(await payload.bind(([1, 2], "keep")).modify_result_async(check_string_async), Result[tuple[list[str], str]])
    assert_type(await payload.bind(([1, 2], "keep")).modify_validated_async(validate_string_future), Validated[tuple[list[str], str]])
