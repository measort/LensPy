# Decision record — reusable codecs at application boundaries

**Decision.** Keep the application's chosen codec at the serialization boundary. In this experiment two typed callables, `decode(bytes) -> Payload` and `encode(Payload) -> bytes`, cover all three products. Keep this binding in the experiment. The results justify reusing prepared adapters when a caller repeatedly handles the same schema. They provide no evidence for a universal validator or an extra dependency in every LensPy installation.

## Contract tested

All three arms use the **same standard-library dataclass**, with fields `str | None` and `list[int]`. All decode the same UTF-8 JSON bytes and encode instances back to semantically equivalent JSON. The fixture contains 32 integers. Tests also cover a Unicode string, an empty list, malformed JSON, an unknown field and missing required input. Pydantic uses its default `TypeAdapter` validation mode. msgspec binds a typed JSON decoder and an encoder. cattrs generates the structure and unstructure hooks up front and uses the standard-library JSON codec. The latter includes two stages on every wire operation. Timing it against native JSON codecs answers a wire-to-object question, not the isolated cost of cattrs structuring.

| Wire input | Pydantic 2.14.4 | msgspec 0.23.0 | cattrs 26.2.1 + json |
| --- | --- | --- | --- |
| Well-typed payload and encode/decode round trip | Same values | Same values | Same values |
| `"1"` or `true` in the integer list | Converts to 1 | Rejects | Converts to 1 |
| Missing list | ValidationError | ValidationError | ClassValidationError |
| Extra object member | Ignored | Ignored | Ignored |
| Malformed JSON | ValidationError | DecodeError | JSONDecodeError |

## Time and memory

One Windows x64 CPython 3.12.13 run. Medians below are microseconds per call. Nine rounds shuffled arm and phase order. Each preparation constructs a fresh adapter in a warmed process. One-shot measurements time construction and one decode together. They are independently sampled, so noise can make a one-shot median lower than a preparation median. The repeated phases reuse an adapter. Input construction, imports, process startup and correctness assertions are outside the clock.

| Backend | Prepare | One-shot decode | Reused decode | Reused encode | Peak traced bytes, reused decode |
| --- | ---: | ---: | ---: | ---: | ---: |
| Pydantic TypeAdapter | 278.51 | 263.99 | 2.04 | 1.16 | 336 |
| msgspec Decoder/Encoder | 1.37 | 3.00 | 0.83 | 0.42 | 336 |
| cattrs GenConverter + json | 1122.28 | 1172.80 | 8.25 | 4.20 | 1715 |

Each peak is one untimed call under tracemalloc. Native allocator memory and RSS are outside its coverage. msgspec has the lowest measured costs for this schema and rejects both coercion probes. Selection must account for the application's wire rules, model support, error interface and existing pipeline. A converter with application-specific cattrs hooks or Pydantic validators answers a different question.

## Witness, inspection and validation

1. A static type witness lets a checker relate a supplied type expression to the result type. It cannot prove that values on the wire satisfy the annotation.
2. During registration, `typing-inspection` can unpack a PEP 695 alias and report its base type and ordered `Annotated` metadata. The executable probe inspects `Annotated[int, Field(gt=0)]`. Pydantic rejects −1 against the original alias and accepts it against the stripped base. Pass the original expression to its validator whenever metadata has semantics.
3. A reusable validator or converter owns input acceptance, coercion, and errors. Keep it separate from both the optic's focus witness and the access plan. A codec that normalizes input does not automatically satisfy a Lens's get-after-set law for the pre-normalized value. Domain validation may reject a proposed write.

The experiment adds dependencies only to its own uv project. Source and reproduction are in [the experiment directory](../experiments/backend_comparison/). From that directory run:

```sh
uv sync --frozen --python 3.12.13
uv run --frozen python compare.py
uv run --frozen python compare.py --output rerun.json
```

The [raw samples and observed contracts](../experiments/backend_comparison/results.json) include package versions, phase counts, individual samples and per-phase allocation peaks. The [lockfile](../experiments/backend_comparison/uv.lock) pins transitive releases. API references: [Pydantic TypeAdapter](https://docs.pydantic.dev/latest/concepts/type_adapter/), [msgspec typed decoders and encoders](https://github.com/msgspec/msgspec/blob/main/docs/usage.rst), [cattrs hook generation](https://catt.rs/en/stable/customizing.html), [typing-inspection annotation sources and alias expansion](https://typing-inspection.pydantic.dev/latest/api/introspection/).
