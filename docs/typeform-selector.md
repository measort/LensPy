# ADR — Pydantic field witnesses and companion selectors

**Decision.** Adopt `TypeForm[A]` for the existing optional Pydantic field factory on the experimental branch. Three checkers infer the intended type, existing runtime tests pass, and application code keeps its existing spelling. Keep the selector in the repository's experiment directory. Class access is useful for composing a named field, but a companion class duplicates declarations and costs an extra wrapper when reading an instance. Direct field tokens remain sufficient for a single use.

## Which contract changed

For an `Item` declaring `description: str | None`, the expression `pydantic_field(Item, "description", str | None)` now infers `Field[Item, str | None]`. Calling `.optic().set(None)` preserves the source type. Parameterized witnesses such as `dict[str, list[int | None]]` preserve both levels of argument types. These list and dictionary cases already worked in our a7 baseline. The defect reproduced for the union.

| Contract and Python target | mypy 2.4.1, strict | Pyright 1.1.414, strict | ty 1.0.0 |
| --- | --- | --- | --- |
| a7 union, 3.12 | Rejects call, infers `str` | Rejects call, infers `Unknown` | Pass |
| a7 list and nested dictionary, 3.12 | Pass | Pass | Pass |
| Branch union, containers and typed update, 3.12–3.15 | Pass | Pass | Pass |
| Companion class → `Field[Item, str \| None]`, instance → `str \| None`, 3.12–3.15 | Pass | Pass | Pass |
| Wrong source, replacement, container elements and non-type witness, 3.12–3.15 | Five marked lines rejected | Five marked lines rejected | Five marked lines rejected |

The six positive type assertions and five negative lines run on each listed target. Mypy 2.4.1 also passed with `--enable-incomplete-feature=TypeForm` and reported that the feature is enabled by default. Checker versions matter. A preliminary run with ty 0.0.32 rejected the a7 union that ty 1.0.0 accepts. The version-matched results and arguments are in [a7 diagnostics](../verification/type-contracts/a7.json) and the [branch type matrix](../verification/type-contracts/checkers.json).

### Runtime semantics

The optional adapter imports the backport on CPython 3.12–3.14 and native `typing.TypeForm` on 3.15+. The Pydantic extra declares `typing-extensions>=4.13` for Python <3.15. The wheel smoke test uses pip to evaluate its dependency markers in the isolated installation. [PEP 747](https://peps.python.org/pep-0747/) · [typing_extensions release history](https://typing-extensions.readthedocs.io/en/latest/#typing_extensions.TypeForm)

The witness binds a type variable for inference. At token construction, the adapter compares the supplied object to Pydantic's stored field annotation. A wrong field name or a mismatched witness fails then. Static checkers cannot connect an arbitrary field-name string to the model's annotation. The existing factory supports a class or an expression with a runtime origin and rejects `Any`. It does not evaluate forward reference strings, expand named type aliases or reassemble `Annotated` metadata moved by Pydantic. Programs using these forms must supply a supported witness matching the stored field annotation, or define an explicit token.

Writes still rebuild and validate the entire Pydantic model. Field constraints, model-level validators, and coercion follow the model's own policy. The type witness supplies no new runtime validator and adds no reflection to the update path. The experiment changes no profunctor interpretation or optic composition. A coercing or rejecting model update retains the existing limitations on unconditional lens-law claims. Variable-cardinality rewriting has no role in this change. The a7 flat FastAPI CRUD case remains a counterexample to claims about fewer lines or faster updates. [a7 review and raw data](review-0.1.0a7.md)

### Why a companion descriptor

SQLAlchemy's `Mapped.__get__` overloads select an instrumented attribute at class access and a mapped value at instance access. Here `ItemView.description` returns the original LensPy token and `ItemView(item).description` invokes its getter. Only the companion inherits `View[Item]`. The application model keeps its own class, slots and mapper instrumentation. A write is explicit through the token. [SQLAlchemy 2.1.9 mapped descriptor](https://github.com/sqlalchemy/sqlalchemy/blob/41415001f434337e669e71944a15b3505c187c1e/lib/sqlalchemy/orm/base.py#L825-L838) · [prototype](../experiments/type_contracts/selector.py)

Three runtime tests exercised a frozen slotted dataclass, a Pydantic model and a transient SQLAlchemy mapped row. They verified class/instance behavior, reconstruction and original descriptor identity where applicable. The ORM test also builds an ordinary SQL expression from the installed mapped attribute. It uses a new transient row for reconstruction. Attached-row session identity, flush and persistence require their own integration contract. SQLAlchemy and ty are experiment-only requirements.

## Reproduce

Run from the experimental checkout with Python 3.12 and a Node runtime available for Pyright.

```sh
uv sync --frozen --python 3.12 --extra dev --extra pydantic
uv pip install -r experiments/type_contracts/requirements.txt
uv run --no-sync python experiments/type_contracts/check.py --output verification/type-contracts/checkers.json
uv run --no-sync python experiments/type_contracts/test_selector.py
uv run --no-sync python tests/check_typing.py --pyright --report-dir .work-types
uv run --no-sync python -W error::RuntimeWarning -m unittest discover -s tests -q
```

To reproduce the before case, install `measort/LensPy@c4add780e3d37e4bf2cc2fa899592124df4b8f7e` with its dev and Pydantic extras in a separate environment. Copy only `experiments/type_contracts/witness.py` to a directory outside the experimental checkout. Run strict mypy, strict Pyright and ty there with the versions in the matrix and target Python 3.12. This avoids resolving the experimental source on either checker's search path.

| Locally executed check | Result |
| --- | --- |
| Full unit suite with Pydantic 2.14.4 on CPython 3.12.13, 3.13.5, 3.14.4, 3.15.2 | 136 passed on each runtime |
| Pydantic adapter suite on 3.12.13 with Pydantic 2.11.0 and typing-extensions 4.13.0 | 11 passed |
| Whole-source type gates, Python 3.12 target | Both strict checkers passed 88 positive assertions and all 54 negative locations |
| Sdist and wheel, isolated installed wheel on 3.12.13 | Build and byte/license checks passed, 122 tests passed, 14 optional tests skipped |
| Companion descriptor suite on 3.12.13 | 3 passed |

Checker targets in the type matrix are independent of the actual interpreters in the runtime suite. These experiments measure inference, validation boundaries and model compatibility. They do not establish an improvement in execution time.
