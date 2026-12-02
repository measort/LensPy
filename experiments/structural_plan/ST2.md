# ST-2 · Prepared structural programs

For eight sibling string edits on 2,048 blocks, a specialized program that
preserves stage order took 2.848 ms on Linux CI, versus 4.943 ms for reusable
LensPy updates. Allowing pure fusion reduced that to 1.806 ms. With one field
on the same input, LensPy took 0.485 ms, ahead of both specialized programs.
The experiment supports specializing reused, multi-field updates on this
shape. Single-field results and construction costs argue against selecting
this implementation as a general default.

## What gets prepared

`compile_program(operations, strategy=...)` takes paths with a common prefix
of `Field` / `Each` steps and a final sibling `Field`. A prefix may be empty,
and an exact duplicate leaf forms a callback pipeline. Preparation rejects
divergent prefixes, ancestor/descendant edits and root replacement. The
domain is a fixed-shape source with exact built-in lists and dicts and
ordinary string keys in traversed mappings. Different inputs may have
different numbers of rows, including empty lists.

The compiler binds a callable per prefix step and generates straight-line
Python for the sibling fields. Keys and callbacks are bound as data. The
hot walk has exact-container and identity checks. It never enumerates trie
children or looks up operations by index at each focus. [Prototype](st2.py)

| Strategy | Execution and effect contract |
| --- | --- |
| Stage (default) | Collect one column of values per distinct leaf before invoking any callback. Apply operations in declaration order and each operation's focuses in depth-first order. Rebuild from the final columns. Callbacks may log or raise and must leave input objects and structure intact. A structure error during preflight runs zero callbacks. A callback error stops there, with earlier external effects still visible. |
| Pure fusion | Walk once, processing each row's fields in order of first declaration and each duplicate pipeline in declaration order. Every operation must explicitly set `assume_pure_total=True`. The caller guarantees callbacks are pure, total on the input domain, non-mutating and independent across distinct paths. No whole-input preflight takes place. |

Both programs allocate execution state per invocation. They copy a parent on
the first child whose final value changes by identity and preserve untouched
branches. Staged LensPy updates and the sequential reference supply value
and callback-order comparisons on valid inputs. Their container identities
and the timing of malformed-input errors can differ from ST-2. The tests
also cover aliased occurrences, callback re-entry, failure and reuse,
ragged inputs, unusual literal field names and changes that cancel by
identity. [Semantic tests](test_st2.py)

## Benchmark

Each process measures one, 128 and 2,048 blocks, each with one or eight
distinct target fields. All lanes use the same ST-1 document builder,
callback objects and string values. Every suffix edit changes its target.
The benchmark checks result equality against the sequential reference,
source preservation and untouched metadata sharing outside the timed loop.

- **Preparation** starts from leaf keys and prepared callback objects. LensPy
  constructs the common optic prefix once, extends it for each leaf and
  binds each callback to an actual fast-backend `Update`. The plan lanes
  construct paths, operations and a runnable plan from the same edits.
  Each sample builds and discards 30 fresh programs.
- **Hot execution** reuses each prepared callable, including the same LensPy
  `Update` objects, on the original document. Each sample averages ten
  complete calls, including the disposal of their outputs. Both phases use
  two warm-up calls per lane, nine samples, rotated lane order, and a full
  garbage collection outside each timed batch. Tables report medians.
- **Trie controls** use the original ST-1 stage and pure implementations.
  Additional lanes remove just the per-visit counter increments and their
  counter-only guards before timing. The trie, checks, recursion, per-run
  Stats object and rebuild algorithm are retained. Setup of the diagnostic
  interpreter class is outside both phases. [Counter control](st2_controls.py)
- **Handwritten lower bound** uses static one-field and eight-field routines,
  direct field access and unconditional copies for this known, all-changing
  fixture. It binds the same callbacks and makes one pure, focus-major pass.
  Its preparation time covers binding those callbacks to prewritten code.

### Preparation

Microseconds per new runnable program. Raw data also include both trie controls.

| Host | Fields | LensPy updates | ST-1 stage | ST-1 pure | ST-2 stage | ST-2 pure | Handwritten |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Linux CI | 1 | 25.52 | 4.52 | 4.61 | 85.14 | 51.15 | 0.81 |
| Linux CI | 8 | 94.99 | 15.66 | 15.97 | 301.96 | 212.18 | 1.14 |
| Windows | 1 | 30.85 | 5.72 | 5.99 | 117.53 | 78.42 | 0.93 |
| Windows | 8 | 128.43 | 19.66 | 19.57 | 446.42 | 296.48 | 1.66 |

### Hot execution

Microseconds per complete document update on Linux CI, CPython 3.12.16.
Each block contributes one focus per target field.

| Blocks | Fields | LensPy updates | ST-1 stage | ST-1 pure | Stage, counters off | Pure, counters off | ST-2 stage | ST-2 pure | Handwritten |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1 | 1.05 | 4.61 | 2.34 | 4.34 | 2.15 | 2.19 | 1.02 | 0.60 |
| 128 | 1 | 25.64 | 91.66 | 60.78 | 86.21 | 54.66 | 43.14 | 28.60 | 20.98 |
| 2,048 | 1 | 485.47 | 1,575.91 | 1,084.46 | 1,427.33 | 887.76 | 737.04 | 535.03 | 422.04 |
| 1 | 8 | 6.03 | 7.95 | 3.95 | 7.45 | 3.51 | 4.23 | 1.68 | 1.15 |
| 128 | 8 | 211.86 | 421.19 | 272.11 | 377.18 | 216.49 | 160.33 | 106.78 | 83.66 |
| 2,048 | 8 | 4,942.72 | 7,928.79 | 4,426.91 | 7,236.80 | 3,556.80 | 2,848.25 | 1,806.23 | 1,457.52 |

On Windows, CPython 3.12.13, the 2,048-block/eight-field case took
7.831 ms for LensPy, 4.691 ms for ST-2 stage, 2.830 ms for ST-2 pure
and 2.255 ms for handwritten. Both specialized programs beat LensPy in all
nine timing rounds for this case on each host. At one field and 2,048 blocks,
Windows recorded 0.723 ms for LensPy and 0.700 ms for ST-2 pure. The order
of those two medians reverses on Linux.

## Interpretation

Removing counters helped the eight-field Linux trie at 2,048 blocks, but
its stage walk still took 2.54 times the specialized stage time, and its
pure walk took 1.97 times the specialized pure time. The gap survives the
instrumentation control. Specialization also changes field access, list
copying and stage storage, so these ratios measure the whole implementation.
The benchmark does not isolate the contribution of Python code generation
alone.

Preparation can reverse the hot ranking. For eight fields on 128 blocks in
Linux CI, ST-2 stage costs about 207 µs more to build than LensPy and saves
about 52 µs per execution. Adding the separate medians gives an estimated
crossover at five uses for stage and two for pure. At one block the same
estimate is 115 and 27 uses, respectively. These are amortization estimates,
not measured cold-call latencies.

The evidence supports continuing the stage-preserving specialization for
repeated sibling edits, with pure fusion as a separately selected contract.
All measurements here use cheap string callbacks, fixed paths, and changes
at every target. The relative costs for sparse edits, expensive callbacks,
or a real application remain open.

## Reproduce

The measured code is commit `1d189d454ee9ac8f756fc89e7bd3b9f83b3ae271`,
based on ST-1 at `1afdaf0fb35b93ec380db9963caf865be6e70cde`. Run from
the repository root on Python 3.12 or newer.

```sh
python -m unittest discover -s experiments/structural_plan -v
python experiments/structural_plan/benchmark_st2.py --samples 9 --iterations 10 --prepare-iterations 30 --output st2.json
```

Both reports contain all sample means, separate phase medians, environment
details and exact iteration counts. [Linux CI raw JSON](results-st2-ci.json)
· [Windows raw JSON](results-st2-windows.json)
· [Measured workflow and downloadable artifact](https://github.com/measort/LensPy/actions/runs/46840474908)
