# Traversal-aware shared structural plans

This is an isolated experiment, not part of the installed lenspy package.

[ST-2 research report](ST2.md) compares the runtime trie described below with
specialized stage and pure programs, reusable LensPy updates and a handwritten
implementation. It includes separate construction and execution measurements.

[ST-3 research report](ST3.md) tests sharing preparation across callback
profiles under the sequential fast Update contract, using wheel records from
the repository lockfile and directly timed reuse workloads.

[ST-4 research report](ST4.md) tests lazy optic-local description memoization,
separating binding, cold construction, hot execution, and retained memory.

## Question

Can multiple fixed-shape paths share their common Field / Each prefix,
preserve the required callback schedule, and rebuild changed parents once?

The prototype compiles paths into a trie. It exposes two execution strategies:

- stage: preflight all concrete focuses, run operations in declaration order
  and each operation's focuses in depth-first order, then rebuild once;
- pure_fusion: traverse and rebuild in one pass, applying operations at each
  focus. This changes callback scheduling to focus-major order.

Exact duplicate paths are allowed and form a sequential pipeline over the same
focus. Prefix-overlapping paths are rejected. Replacing a parent and one of its
descendants in the same plan has no implicit conflict resolution rule.

## Scope and non-goals

- Exact built-in dict and list only.
- Field(key) and EACH path steps only.
- Stable finite focus sets; no insertion, deletion, or expansion.
- No user-defined getters, setters, descriptors, validators, or adapters.
- No async scheduling, checked effects, or cross-operation DAG.
- No claim that arbitrary Python callables are pure or total.

The plan is source-free and stores no per-execution values. Per-run focus
references, replacements, and counters are local to execute_with_stats.

## Semantic contracts

### Stage strategy

The default stage strategy preflights every address before invoking the first
callback. Operations then run in declaration order, with each operation's
focuses visited in depth-first order. On valid fixed-shape input, this matches
the callback event order of sequential application for pairwise-disjoint paths
and exact duplicate paths.

A missing key or wrong container is reported before any callback runs. This
differs from a naive sequential traversal that may already have invoked
callbacks on earlier focuses before discovering a later missing key.

### Pure fusion strategy

Use SharedPlan(operations, strategy="pure_fusion") only when every operation
explicitly sets assume_pure_total=True. This is a caller assertion, not a
property inferred or proven by Python.

Pure fusion changes scheduling from operation-major to focus-major. It is
valid only when callbacks are pure, total, do not mutate the source or focused
objects, and transformations on distinct paths are independent. The structure
must remain fixed during execution. If these conditions are not known, use the
default stage strategy.

### Shared guarantees

The executor does not mutate source containers. If every callback returns its
input by identity, the original root is returned by identity. Unmodified
branches remain shared. A callback exception in stage mode stops execution;
external side effects already performed are not rolled back.

## Run

    python -m unittest -v
    python benchmark.py --samples 7 --iterations 10 --output results.json

The benchmark compares sequential traversal/rebuild, stage-preserving shared
execution, pure fusion, and a shape-specific handwritten fused lower bound.
It checks output equivalence and source preservation before timing. The
handwritten lower bound is only valid for the pure, total, independent string
callbacks used by this fixture; it deliberately uses focus-major scheduling.

## Relationship to LensPy

LensPy's existing Patch already builds a shared address tree for a finite set
of disjoint, statically addressable edits. This experiment adds dynamic Each
expansion and compares two ways to execute a shared plan. It does not change or
replace Patch, Traversal, or any public API.

## ST-1.1 CI smoke measurements

The recorded ST-1.1 run used CPython 3.12.16 on GitHub Actions (Ubuntu x86_64), with
7 samples and 10 executions per sample. It compares the current LensPy fast
runner (one prepared optic per leaf path) as well as the generic and handwritten
strategies. Medians are in microseconds:

| Focuses | Transforms | Sequential | LensPy | Stage shared | Pure fusion | Handwritten fused |
|---:|---:|---:|---:|---:|---:|---:|
| 128 | 1 | 66.9 | 36.3 | 138.9 | 87.5 | 50.9 |
| 128 | 2 | 132.7 | 73.8 | 203.7 | 124.1 | 72.3 |
| 128 | 4 | 277.9 | 150.1 | 346.9 | 208.7 | 125.1 |
| 128 | 8 | 569.3 | 296.9 | 633.9 | 376.2 | 228.3 |
| 512 | 1 | 257.6 | 139.5 | 535.4 | 343.0 | 197.2 |
| 512 | 2 | 599.6 | 340.7 | 854.1 | 517.9 | 308.1 |
| 512 | 4 | 1257.2 | 687.7 | 1496.5 | 880.1 | 543.8 |
| 512 | 8 | 2317.1 | 1276.2 | 2804.6 | 1543.7 | 945.6 |
| 2048 | 1 | 1187.0 | 671.5 | 2346.0 | 1525.2 | 943.7 |
| 2048 | 2 | 2569.9 | 1501.9 | 3753.0 | 2237.7 | 1397.7 |
| 2048 | 4 | 5596.9 | 3512.6 | 6746.1 | 3552.0 | 2217.8 |
| 2048 | 8 | 11326.5 | 6553.1 | 12032.8 | 6356.0 | 4051.1 |

### Interpretation

- The stage-preserving shared plan is slower than LensPy's existing fast
  runner in every measured case. Its preflight, focus snapshot and second
  traversal do not pay for themselves here.
- Pure fusion becomes competitive only for larger focus sets and several
  independent transformations. At 2048 focuses / 8 transforms it is about
  1.03x faster than LensPy's hot execution (6.36 ms vs 6.55 ms), while its
  preparation is much cheaper (16 μs vs 376 μs for constructing eight
  independent LensPy updates).
- That small hot-path difference is not enough to justify a public generic
  fusion engine yet. The result depends on this exact dict/list fixture and
  explicitly pure, total callbacks.
- The shape-specific handwritten fused implementation remains fastest. In the
  2048-focus / 8-transform case, LensPy took 1.62x its time and the sequential
  reference took 2.80x its time. It is not a
  general-purpose alternative: it knows the data shape and may reorder
  callbacks only because this benchmark's transformations are pure, total and
  independent.

The current LensPy comparison builds one independent optic/update per leaf
path, so its preparation cost is included separately and it does not benefit
from a shared preparation plan. In a long-lived application, prepared updates
can be reused; hot execution and one-shot total cost must therefore be
considered separately.

The raw samples, preparation times and structural counters are in
[results-ci-smoke.json](results-ci-smoke.json); see the
[workflow run](https://github.com/measort/LensPy/actions/runs/46836291893).

The present conclusion is deliberately conservative: the shared plan reduces
structural work, but the stage strategy is not a performance win. Pure fusion
can approach the current LensPy runner in a narrow high-cardinality case, but
the handwritten lower bound remains substantially faster. The next research
step should investigate whether multiple operations can share preparation
without adding a generic runtime traversal interpreter.


[ST-5 research report](ST5.md) explores a callback-independent Binder algebra
that interprets existing Profunctor recipes once and binds multiple callbacks
into ordinary fast Updates.


[ST-6 research report](ST6.md) tests whether callback-independent recipe
binders can delegate to both FastP and FunctionP while preserving their
backend-specific semantics.
