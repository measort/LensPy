# ST-3 · Sharing preparation across sequential LensPy updates

Sharing preparation roughly halved the time to bind three callbacks. On the
298-wheel catalog, ordinary LensPy updates matched or beat the generated
walker in median hot time on both hosts. The cheap closure family paid off
on the one-wheel input when four callback profiles shared its setup.

## Why this experiment follows ST-2

[PR #8](https://github.com/measort/LensPy/pull/8) was an open draft at
`11a5c97658ea4246d4f74d650db78519beb9d3e1`, 31 commits ahead of its
merge base, `main@becff4d7755fd21278a0d8d643e477cfae76e12c`. Its 13
added files contain the experiment, measurements and dedicated workflow.
Its discussion, review list and review threads were empty. All ten CI
jobs on that head passed. [Package checks](https://github.com/measort/LensPy/actions/runs/46841266999)
· [Experiment checks](https://github.com/measort/LensPy/actions/runs/46841266996)

[ST-1](README.md) interpreted a shared path trie, with distinct stage and
pure-fusion schedules. [ST-2](ST2.md) specialized the shared sibling walk
and already compared it to reusable fast LensPy updates. On Linux its
2,048-row, eight-field stage program took 2.848 ms, compared with 4.943 ms
for LensPy. All eight fields changed in every row. ST-2 bound callbacks
during compilation and estimated the crossover from separate setup and
execution medians.

ST-3 asks whether callers can prepare actual optics once, bind several
callback profiles, and still observe ordinary sequential Update behavior.
For example, suppose two rows both have a left field and the second lacks
its right field. A LensPy left-then-right update calls left twice and right
once before raising `KeyError`. ST-2 stage discovers the missing right
field before the first callback. Its identity-based rebuilding can also
return the original row after an identity edit. A fast LensPy item update
copies that row. These differences determine which work can be shared.

## Runners and semantic checks

The [prototype](st3.py) interprets private recipes of public
`item(str, ...)` and `each_list(...)` compositions during preparation.
The resulting family accepts one callback per optic and returns real
LensPy `Update` objects composed with `.then()`. Each stage reads the
previous stage's output. Callbacks, live list iteration, container checks
and field copies execute at their ordinary positions. No source is
retained by the family.

| Runner | Work shared between callback profiles |
| --- | --- |
| LensPy | Retains the three composed optics. Binding calls their ordinary fast `.modify()` methods and chains the resulting updates. Hot calls reuse that chain. |
| Closure | Interprets the optics once, renders their descriptions and builds a callback-parameterized walker per distinct path. |
| Specialized | Also shares a generated code template within the family for paths with the same sequence of item/list steps. Data keys are bound once per distinct path. Each new profile binds its own callbacks to the prepared walkers. |
| Handwritten | Fixes the three sequential column walks in Python source and binds the same callbacks. It uses the same exact-container checks, copies a mapping after its callback, and preserves empty-list identity. |

A binding-only control pre-renders each LensPy optic's display description
and keeps its recipe and ordinary `.modify()` implementation. This measures
the contribution of display work without changing the hot runner. Its
one-time setup is outside the binding measurement.

The [nine differential tests](test_st3.py) run each family against an actual
LensPy Update chain. Cases include all 30 item/list shapes of lengths 1–4,
ragged and aliased inputs, identity edits, overlapping paths, type-changing
updates, callback traces, first exception, mutations during a callback,
re-entry and independent reuse of differently bound updates. The tests
also check `.compile()` identity, composition and display. This experiment
covers synchronous built-in item/list recipes. General custom recipes,
checked updates, async effects and other adapters have their own semantics.

## Measurement

The [benchmark](benchmark_st3.py) reads this repository's `uv.lock` at
LF-normalized SHA-256 `ffa0005c11912132882f72d820100e34bfddf463d5e8ef7c645c6811c977e6b2`.
It uses the first package (one wheel) and the full catalog (17 packages,
298 wheels, 0–98 per package). It supplies an empty wheel list for the
local package. Each of four synthetic mirror profiles overrides URL, hash
and size for eight or nine records in the full catalog. Parsing and
building these callbacks happen outside the timers.

Each host used one process and eight rotated timing rounds. After two
warm-up calls per lane, each timed batch averaged 30 preparations or
bindings, 12 hot executions, or three complete sessions. A full garbage
collection preceded each timed batch. Each lane receives the same
callbacks and the same original source. Value, source preservation and
container identity are checked outside timing. Results below are medians
of batch means, in microseconds.

Each complete session constructs the optics where applicable, prepares
one family, binds each distinct profile once, and applies each bound update
to the original document the specified number of times. Dividing that
observed session time by its execution count gives the per-execution
figures below. The raw reports also contain every whole-session sample.

## Results

Linux CI used CPython 3.12.16 on x86-64. Windows used CPython 3.12.13 on
AMD64. The first three columns below time construction once. The remaining
columns time binding one three-stage profile from already prepared inputs.

| Host | Three optics | Closure family | Specialized family | Bind LensPy | Bind LensPy, cached description | Bind closure | Bind specialized | Bind handwritten |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux | 43.38 | 19.95 | 307.26 | 41.36 | 31.24 | 21.56 | 21.58 | 0.33 |
| Windows | 32.11 | 13.71 | 232.78 | 34.21 | 22.31 | 14.44 | 14.75 | 0.27 |

Both shared families approximately halved binding time on both hosts.
Caching only the display text reduced the Linux LensPy median from
41.36 to 31.24 µs and the Windows median from 34.21 to 22.31 µs.
Part of the gain is therefore available while retaining the original
execution engine. The specialized family still cost 307.26 µs to prepare
on Linux and 232.78 µs on Windows, in addition to constructing the optics.

### Hot time for one prebound profile

| Host | Wheels | LensPy | Closure | Specialized | Handwritten |
| --- | ---: | ---: | ---: | ---: | ---: |
| Linux | 1 | 4.21 | 4.37 | 4.14 | 3.16 |
| Linux | 298 | 292.31 | 313.82 | 299.52 | 260.98 |
| Windows | 1 | 3.71 | 3.92 | 3.50 | 2.46 |
| Windows | 298 | 246.63 | 267.07 | 246.97 | 204.67 |

### Measured session time per execution

Profiles × uses gives the number of distinct bindings and calls per binding.
Each row includes setup and disposal. Compare runners within a host and row.

| Host | Wheels | Profiles × uses | LensPy | Closure | Specialized | Handwritten |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux | 1 | 1 × 1 | 120.56 | 122.46 | 471.03 | 5.82 |
| Linux | 1 | 4 × 1 | 70.33 | 52.75 | 142.04 | 4.13 |
| Linux | 1 | 1 × 8 | 18.44 | 18.65 | 62.02 | 3.19 |
| Linux | 1 | 4 × 8 | 12.06 | 10.31 | 21.50 | 2.98 |
| Linux | 298 | 1 × 1 | 438.58 | 459.18 | 797.79 | 273.44 |
| Linux | 298 | 4 × 1 | 378.84 | 383.26 | 459.35 | 268.46 |
| Linux | 298 | 1 × 8 | 320.31 | 342.35 | 370.07 | 268.64 |
| Linux | 298 | 4 × 8 | 311.50 | 332.80 | 326.49 | 264.76 |
| Windows | 1 | 1 × 1 | 95.93 | 96.55 | 376.43 | 5.07 |
| Windows | 1 | 4 × 1 | 52.73 | 39.73 | 128.45 | 3.35 |
| Windows | 1 | 1 × 8 | 15.03 | 15.09 | 52.65 | 2.78 |
| Windows | 1 | 4 × 8 | 9.13 | 7.88 | 17.36 | 2.25 |
| Windows | 298 | 1 × 1 | 348.53 | 378.77 | 715.67 | 219.60 |
| Windows | 298 | 4 × 1 | 354.31 | 323.20 | 354.76 | 214.27 |
| Windows | 298 | 1 × 8 | 259.40 | 274.63 | 300.15 | 209.43 |
| Windows | 298 | 4 × 8 | 251.13 | 265.10 | 257.32 | 202.94 |

## Research decision

Keep ordinary reusable fast Updates for this workload. On the full catalog
the generated walker took 299.52 µs hot against 292.31 µs for LensPy on
Linux. On Windows the two medians were within 0.4 µs. With four callback
profiles used eight times each, specialization was slower end to end on
both hosts. The cost of each sequential field walk and its copies recurs
at every invocation. ST-2 removed some of that work under a different
contract.

The inexpensive closure family did earn back its setup for the one-wheel
case with four profiles. With one call per profile it reduced end-to-end
time per execution from 70.33 to 52.75 µs on Linux and from 52.73 to
39.73 µs on Windows. It was slower in the 298-wheel hot loop on both
hosts. The full-catalog four-profile, one-use session changed rank between
hosts. These samples support a narrow follow-up on caching rendered
descriptions in applications that bind frequently. Measure real binding
frequency and retained memory before considering a package change.

The input records are real, the sparse overrides are synthetic, and each
host contributed one process. Small timing differences do not establish a
portable ranking. The measured sessions cover up to four profiles and
eight uses per profile.

## Reproduce

Measured implementation `b38e1f534628505179e45129a97697289a2981df`.
Run from the repository root with CPython 3.12 or later.

```sh
python -m unittest discover -s experiments/structural_plan -v
python experiments/structural_plan/benchmark_st3.py --samples 8 --iterations 12 --prepare-iterations 30 --batch-iterations 3 --output st3.json
```

[Windows raw samples](results-st3-windows.json) · [Linux raw samples](results-st3-ci.json)
· [Measured experiment workflow and artifacts](https://github.com/measort/LensPy/actions/runs/46844858269)
· [Package CI on the measured code](https://github.com/measort/LensPy/actions/runs/46844858289)
