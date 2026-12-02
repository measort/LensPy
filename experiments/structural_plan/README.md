# Traversal-aware shared structural plan (ST-1.1)

This is an isolated experiment, not part of the installed lenspy package.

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

## CI smoke measurements (not a release benchmark)

The latest run used CPython 3.12.16 on GitHub Actions (Ubuntu x86_64), with
7 samples and 10 executions per sample. Medians are in microseconds:

| Focuses | Transforms | Sequential | Stage shared | Pure fusion | Handwritten fused |
|---:|---:|---:|---:|---:|---:|
| 128 | 1 | 82.6 | 178.3 | 114.0 | 61.8 |
| 128 | 2 | 173.5 | 276.3 | 172.1 | 92.6 |
| 128 | 4 | 365.4 | 470.5 | 286.6 | 159.0 |
| 128 | 8 | 752.7 | 871.8 | 532.3 | 298.0 |
| 512 | 1 | 351.2 | 730.5 | 469.4 | 265.5 |
| 512 | 2 | 804.3 | 1171.3 | 716.5 | 399.4 |
| 512 | 4 | 1578.3 | 1968.7 | 1174.6 | 681.4 |
| 512 | 8 | 3173.5 | 3859.0 | 2164.1 | 1229.2 |
| 2048 | 1 | 1569.7 | 3148.4 | 1999.2 | 1219.1 |
| 2048 | 2 | 3637.5 | 5150.6 | 3011.7 | 1777.2 |
| 2048 | 4 | 6663.8 | 8695.9 | 4806.4 | 3176.7 |
| 2048 | 8 | 14162.9 | 15884.1 | 8693.8 | 5033.2 |

The stage strategy is slower than sequential for this fixture. The extra focus
snapshot and second traversal outweigh the saved rebuild work, despite
preserving operation-major callback order.

Pure fusion is slower for a single transformation. With multiple independent
transformations it improves over sequential: at 2048 focuses and 8 transforms,
it is about 1.63x faster. It still trails the shape-specific handwritten fused
loop, which is about 2.81x faster than sequential. The handwritten baseline is
only valid for the pure, total, independent callbacks in this fixture; it
deliberately uses focus-major scheduling.

At 2048 focuses and 8 transforms, stage and pure fusion both reduce structural
work from 16,648 to 16,417 dict reads, from 16,640 to 2,080 list visits, from
16,648 to 2,081 dict rebuilds, and from 264 to 33 list rebuilds. The modest
dict-read reduction reflects that every operation targets a distinct leaf
field; the shared prefix primarily eliminates repeated list traversal and
parent reconstruction.

Plan preparation for this case was approximately 22.5 microseconds for the
stage plan and 18.2 microseconds for pure fusion. The raw samples and counters
are in [results-ci-smoke.json](results-ci-smoke.json); see the
[workflow run](https://github.com/measort/LensPy/actions/runs/46835799796).

These results support a narrow conclusion: shared structure reduces work, but
a generic stage-preserving interpreter does not yet turn that into a speedup.
Pure fusion can, under restrictive effect assumptions, but it still trails a
shape-specific implementation. This is evidence for further plan
specialization, not a reason to add a public LensPy API yet.
