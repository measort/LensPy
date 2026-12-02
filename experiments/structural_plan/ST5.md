# ST-5 · Callback-independent Profunctor recipe binders

## Research question

ST-3 prepared a family of built-in paths by extracting private item/list recipes.
ST-5 asks whether callback-independent preparation can be derived from the existing
Profunctor recipe algebra itself, rather than from a second path interpreter.

The prototype interprets one optic recipe into a Binder:

    Binder = Callable[[FocusCallback], SourceRunner]

A prepared optic retains this Binder. Each callback binding supplies a new
focus callback and receives an ordinary LensPy Update. The Update still executes
the same fast structural walk; only recipe interpretation is moved out of the
binding path.

## Algebra

The experimental FastBinderP represents each Profunctor program as a function
from a focus callback to a source runner. Its dimap, first, right, wander, lens,
prism, affine, item and each_list operations build this callback-parameterized
program. It is intentionally a fast-backend prototype.

The optic recipe is interpreted once:

    binder = optic._recipe(FastBinderP(), identity_binder)

Binding then supplies the callback:

    run = binder(callback)
    update = Update(run, description, backend="fast")

The resulting Update is composed with the existing Update.then().

## Purity contract

Recipe interpretation is user-extensible. Caching it changes how often
recipe code executes. Therefore prepare_optic requires an explicit
assume_pure_recipe=True assertion. This is not inferred from Python callables.

The prototype is limited to recipes that are stable and side-effect-free during
interpretation. It does not claim that every custom recipe is safe to cache.
The callback itself is not cached; each binding gets an independent runner.
No source object or callback is retained by PreparedOptic.

## Semantic tests

test_st5.py compares prepared binders against ordinary fast Updates for nested
item/each_list paths, empty traversals, type-changing traversals, custom lens
and traversal recipes, prism/affine match and miss cases, callback ordering,
exceptions, re-entry/reuse and independent callbacks.

The experiment is deliberately synchronous and fast-backend-only. Async and
checked recipes are not included.

## Benchmark

benchmark_st5.py compares:
- ordinary reusable LensPy fast Updates;
- ST-5 per-optic prepared recipe binders;
- ST-3 closure and specialized families;
- the ST-3 handwritten baseline.

It separates optic construction, binder/family preparation, binding, hot
execution and complete sessions. The fixture reuses the ST-3 uv.lock wheel
catalog and synthetic sparse callback profiles so the comparisons share the
same inputs and callbacks.

## Linux CI results

The measured host was GitHub Actions Ubuntu x86-64, CPython 3.12.16.
The benchmark used 8 samples, 12 hot executions, 30 preparation iterations
and 3 complete-session iterations per sample. Times are median microseconds.

### Preparation and binding

| Phase | LensPy | ST-5 binder | ST-3 closure | ST-3 specialized |
|---|---:|---:|---:|---:|
| Construct three public optics | 47.02 | — | — | — |
| Prepare from retained optics | — | 7.76 | 19.89 | 313.35 |
| Bind one profile from retained preparation | 31.67 | 24.90 | 21.57 | 21.68 |

ST-5 preparation is about 2.6x faster than ST-3 closure preparation and about
40x faster than the generated specialized family in this fixture. Its binding
is about 21% faster than ordinary LensPy, but remains about 15% slower than
ST-3 closure/specialized binding. This is the tradeoff of using the general
Profunctor binder rather than a path-specific walker.

### Hot execution

| Workload | LensPy | ST-5 binder | ST-3 closure | ST-3 specialized | Handwritten |
|---|---:|---:|---:|---:|---:|
| One wheel | 3.98 | 4.01 | 4.18 | 3.92 | 3.09 |
| 298 wheels | 294.77 | 296.18 | 316.10 | 291.92 | 262.31 |

ST-5 hot execution is effectively tied with the current LensPy runner. It does
not fuse the three sequential walks, so it should not be expected to beat the
specialized or handwritten implementations on hot execution.

### Complete sessions

Per-execution median including construction, preparation, binding and calls:

| Fixture | Profiles × uses | LensPy | ST-5 binder | ST-3 closure | ST-3 specialized |
|---|---:|---:|---:|---:|---:|
| One wheel | 1 × 1 | 127.27 | 122.92 | 124.09 | 475.95 |
| One wheel | 4 × 1 | 61.05 | 54.52 | 52.77 | 142.35 |
| One wheel | 1 × 8 | 19.53 | 19.17 | 19.34 | 63.21 |
| One wheel | 4 × 8 | 11.16 | 10.30 | 10.27 | 21.30 |
| 298 wheels | 1 × 1 | 440.69 | 437.20 | 460.49 | 797.72 |
| 298 wheels | 4 × 1 | 369.78 | 361.96 | 382.20 | 450.40 |
| 298 wheels | 1 × 8 | 317.70 | 321.25 | 344.26 | 362.80 |
| 298 wheels | 4 × 8 | 307.10 | 308.02 | 329.62 | 317.77 |

The complete-session differences are small and should not be treated as
portable wins from a single Linux host. ST-5 is competitive with ordinary
LensPy when multiple callback profiles reuse the prepared binder, but it does
not consistently improve repeated execution of the full 298-wheel document.

Raw measurements, all samples and phase data are in
[results-st5-ci.json](results-st5-ci.json); see the
[experiment workflow](https://github.com/measort/LensPy/actions/runs/46853538548).

## Interpretation

The experiment validates a useful architecture distinction:

- A Profunctor recipe can be interpreted into a callback-independent Binder.
- Binding that Binder produces an ordinary fast Update, preserving the current
  Update composition and execution semantics.
- The approach is more general than extracting item/list paths, but its
  binding cost remains higher than the specialized ST-3 family.
- It avoids ST-3's expensive generated-code preparation and is substantially
  cheaper to prepare.
- It does not fuse traversals or rebuilds, so it is not a hot-path optimizer.

This suggests a possible future role for callback-independent binders as a
preparation abstraction, not as a replacement execution engine. Before any
core integration, measure more recipe kinds and clarify the purity contract
for custom recipe authors. The current prototype requires an explicit
assume_pure_recipe=True assertion because caching changes recipe interpretation
frequency.

## Validation

All 43 structural experiment tests passed, including the eight ST-5
differential tests. The complete source runtime suite passed. Package CI passed
typing, distribution, Python 3.12–3.15 core/minimum/current configurations and
the pinned FastAPI application:
[package workflow](https://github.com/measort/LensPy/actions/runs/46853538567).
The ST-5 experiment and its ST-4 Windows lane passed:
[experiment workflow](https://github.com/measort/LensPy/actions/runs/46853538548).

## Status

ST-5 remains a research-only prototype. No package source, public API or main
changes are proposed. Windows ST-5 benchmarking and broader custom recipe
coverage remain future work.
