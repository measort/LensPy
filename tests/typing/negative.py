"""Intentionally invalid public API usages. Every E line must be rejected."""

from dataclasses import dataclass, replace

from lenspy import (
    Hit,
    Miss,
    Ok,
    Valid,
    at_index,
    each_list,
    edit,
    edit_with,
    edit_with_async,
    item,
    lens,
    patch,
    patch_async,
    prism,
)


@dataclass(frozen=True)
class Person:
    age: int


def get_age(source: Person) -> int:
    return source.age


def put_age(source: Person, value: int) -> Person:
    return replace(source, age=value)


def match_positive(value: int) -> Hit[int] | Miss[int]:
    return Hit(value) if value > 0 else Miss(value)


def identity(value: int) -> int:
    return value


age = lens(get_age, put_age, name="Person.age")
age.set("thirty")  # E: replacement must be int
age.modify(str)  # E: monomorphic User field cannot become str
age.view("not a Person")  # E: source type must match
age.modify(lambda value: value + "one")  # E: lambda receives int, not Any
age.then(item("x", int))  # E: focused int is not dict[str, int]

each_list(int, str).modify(lambda value: value + 1)  # E: target type must be str
each_list(int).reader()  # E: many foci do not provide single-focus reader

positive = prism(match_positive, identity, name="positive")
positive.view(1)  # E: a prism is not a total single-focus lens
age.select(str).set("bad")  # E: Getter is read-only

age.modify_result(lambda value: Ok(str(value)))  # E: Ok must contain the write type
age.modify_result(lambda value: Valid(value))  # E: the two effects are distinct
age.modify_validated(lambda value: Ok(value))  # E: the two effects are distinct
text_items = each_list(int, str)
text_items.modify_validated(lambda value: Valid(value))  # E: target is str
edit(each_list(int), 1)  # E: patches address a single slot
edit(at_index(0, int), "bad")  # E: slot requires int
patch(edit(item("n", int), 1), edit(at_index(1, int), 2))  # E: roots disagree


def plain(value: dict[str, int]) -> dict[str, int]:
    return value


patch(edit(item("n", int), 1), validate=plain)  # E: validator returns Validated


def put_float(source: Person, value: float) -> str:
    return str(value)


edit(lens(get_age, put_float, name="type-changing"), 1)  # E: monomorphic lens required


async def increment_async(value: int) -> int:
    return value + 1


async def stringify_async(value: int) -> str:
    return str(value)


async def wrong_input(value: str) -> int:
    return len(value)


age.modify_async(identity)  # E: callback must return an Awaitable
age.modify_async(stringify_async)  # E: field write type remains int
age.modify_async(wrong_input)  # E: focus type is int
text_items.modify_async(increment_async)  # E: traversal target is str
bad_root = age.modify_async(increment_async)("bad root")  # E: source remains Person
age.modify_async(increment_async).then_async(str)  # E: chaining requires Awaitable
age.select(str).modify_async(stringify_async)  # E: Getter is read-only


async def result_int(value: int) -> Ok[int]:
    return Ok(value)


async def validation_int(value: int) -> Valid[int]:
    return Valid(value)


async def result_wrong_focus(value: str) -> Ok[int]:
    return Ok(len(value))


age.modify_result_async(lambda value: Ok(value))  # E: an immediate Result is not Awaitable
age.modify_validated_async(lambda value: Valid(value))  # E: an immediate Validated is not Awaitable
age.modify_result_async(validation_int)  # E: Validated differs from Result
age.modify_validated_async(result_int)  # E: Result differs from Validated
age.modify_result_async(result_wrong_focus)  # E: focus type is int
text_items.modify_result_async(result_int)  # E: target is str
text_items.modify_validated_async(validation_int)  # E: target is str
age.modify_result_async(increment_async)  # E: awaited value must wrap the replacement
bad_checked_source = age.modify_validated_async(validation_int)("bad")  # E: source remains Person
age.select(str).modify_result_async(result_int)  # E: Getter is read-only
each_list(int).select(str).modify_validated_async(validation_int)  # E: Fold is read-only
age.modify_result(result_int)  # E: sync Result does not accept a coroutine
age.modify_validated(validation_int)  # E: sync Validated does not accept a coroutine
edit_with(age, increment_async)  # E: sync Patch edit cannot await a callback

edit_with_async(age, identity)  # E: async edit must return an Awaitable
edit_with_async(age, stringify_async)  # E: replacement must remain int
edit_with_async(age, wrong_input)  # E: focus type must be int
edit_with_async(each_list(int), increment_async)  # E: edit must address a single monomorphic lens
edit_with_async(lens(get_age, put_float, name="type-changing"), increment_async)  # E: mono lens required
async_age_edit = edit_with_async(age, increment_async)
patch(async_age_edit)  # E: sync Patch does not accept AsyncEdit
patch_async(async_age_edit, edit(item("n", int), 1))  # E: roots disagree
patch_async(edit(item("n", int), 1), async_age_edit)  # E: roots disagree


def sync_validate(value: Person) -> Valid[Person]:
    return Valid(value)


async def async_validate(value: Person) -> Valid[Person]:
    return Valid(value)


async def async_not_validated(value: Person) -> Person:
    return value


patch_async(async_age_edit, validate=async_validate)  # E: sync validator returns Validated
patch_async(async_age_edit, validate_async=sync_validate)  # E: async validator must return Awaitable
patch_async(async_age_edit, validate_async=async_not_validated)  # E: awaited validator returns Validated
bad_patch_source = patch_async(async_age_edit)("bad")  # E: source remains Person


async def invalid_bound_callbacks() -> None:
    await age.bind(Person(1)).modify_result_async(validation_int)  # E: bound Result still rejects Validated
    await age.bind(Person(1)).modify_validated_async(result_int)  # E: bound Validated still rejects Result
    await age.bind(Person(1)).modify_result_async(lambda value: Ok(value))  # E: bound async still requires Awaitable
