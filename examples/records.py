"""Run after installing the local checkout: python examples/records.py."""

from dataclasses import dataclass

from lenspy import Field, dataclass_field, each_list, field, item


@dataclass(frozen=True, slots=True)
class Address:
    city: str


@dataclass(frozen=True, slots=True)
class User:
    name: str
    age: int
    address: Address


class UserFields:
    name: Field[User, str] = dataclass_field(User, "name", str)
    age: Field[User, int] = dataclass_field(User, "age", int)
    address: Field[User, Address] = dataclass_field(User, "address", Address)


class AddressFields:
    city: Field[Address, str] = dataclass_field(Address, "city", str)


def main() -> None:
    user = User("Louis", 25, Address(" Shanghai "))
    city = field(UserFields.address).then(field(AddressFields.city))
    clean_city = city.modify(str.strip)
    changed = clean_city(user)
    assert changed.address.city == "Shanghai"
    assert user.address.city == " Shanghai "
    print(city)
    print(clean_city)
    print(changed)

    ages = each_list(User).then(field(UserFields.age))
    users = [user, User("Ada", 30, Address("London"))]
    assert ages.collect(users) == [25, 30]
    assert ages.modify(lambda age: age + 1)(users)[1].age == 31
    print(ages.preview(users))

    count = item("count", int)
    values = {"count": 3, "limit": 10}
    assert count.modify(lambda n: n + 1)(values) == {"count": 4, "limit": 10}
    assert count.view(values) == 3

    to_text = each_list(int, str).modify(str)
    assert to_text([1, 2, 3]) == ["1", "2", "3"]
    print(to_text)


if __name__ == "__main__":
    main()
