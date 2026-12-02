# Traversal-aware shared structural plan (ST-1.1)

This is an isolated experiment, not part of the installed lenspy package.

## Question

Can multiple fixed-shape paths share their common Field / Each prefix,
preserve operation order, and rebuild changed parents once?

The prototype compiles operation paths into a trie. It then:

1. traverses the trie once and records each concrete focus address;
2. executes operations in declaration order, with each operation visiting
   focuses in depth-first order;
3. rebuilds bottom-up, copying only containers whose child identity changed.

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
addresses, replacements, and counters are local to execute_with_stats.

## Semantic contract and limitations

For each operation, callbacks run in depth-first traversal order. Operations
run in declaration order. On valid fixed-shape input, this callback event order
matches applying each operation sequentially, provided paths are pairwise
disjoint except for exact duplicate paths.

Exact duplicate paths see the result of the preceding operation at that focus.
The original input is never mutated by the executor. If every callback returns
its input by identity, the original root is returned by identity. Unmodified
branches remain shared.

The executor preflights every address before invoking the first callback. Thus
a missing key or wrong container is reported before any callback runs. This is
deliberate, but differs from a naive sequential traversal that may already have
run callbacks on earlier focuses before discovering a later missing key.
Semantic equivalence is claimed only for valid input structures.

Callbacks must not mutate source containers or focused mutable objects in place.
They may have external side effects, but their order is preserved. If a callback
raises, execution stops immediately; no reconstruction is attempted. External
side effects already performed by callbacks are not rolled back.

## Run

    python -m unittest -v
    python benchmark.py --samples 7 --iterations 10 --output results.json

The benchmark reports preparation separately from execution, checks output
equivalence and source preservation before timing, and includes traversal and
rebuild counters. Results are workload-specific and should not be generalized
to Pydantic or arbitrary Python models.

## Relationship to LensPy

LensPy's existing Patch already builds a shared address tree for a finite set
of disjoint, statically addressable edits. This experiment adds a distinct
Each edge and tests dynamic focus enumeration. It does not change or replace
Patch, Traversal, or any public API. A later experiment can compare this
prototype with the existing PTraversal fast runner and determine whether the
trie is worth integrating.


## CI smoke measurements (not a release benchmark)

The first implementation represented every concrete focus with an address tuple
and used an address-to-replacement dictionary. On the initial smoke run this
representation reduced traversal/rebuild counters but was slower in nearly all
cases. It was replaced with per-trie-node focus slots and cursor-based rebuild,
removing per-focus address construction and dictionary lookup.

The subsequent run used CPython 3.12.16 on GitHub Actions (Ubuntu x86_64), with
3 samples and 3 executions per sample. It is a smoke measurement, not a stable
performance claim. Median execution times in microseconds:

| Focuses | Transforms | Sequential | Shared plan | Ratio (seq/shared) |
|---:|---:|---:|---:|---:|
| 128 | 1 | 83.0 | 175.3 | 0.47x |
| 128 | 2 | 164.1 | 201.8 | 0.81x |
| 128 | 4 | 352.7 | 253.2 | 1.39x |
| 128 | 8 | 706.3 | 350.9 | 2.01x |
| 512 | 1 | 340.5 | 701.7 | 0.49x |
| 512 | 2 | 731.7 | 806.3 | 0.91x |
| 512 | 4 | 1441.2 | 1027.5 | 1.40x |
| 512 | 8 | 2904.2 | 1664.6 | 1.74x |
| 2048 | 1 | 1490.9 | 3043.9 | 0.49x |
| 2048 | 2 | 2997.3 | 3521.0 | 0.85x |
| 2048 | 4 | 5963.2 | 4647.2 | 1.28x |
| 2048 | 8 | 12792.8 | 6971.7 | 1.83x |

The shared plan performs worse for one and two transformations. It becomes
competitive at four transformations in this fixture and improves further at
eight. The plan preparation cost is reported separately in the raw file.

At 2048 focuses and 8 transforms, the shared plan reduced measured structural
operations from 16,648 to 2,081 dict reads, from 16,640 to 2,080 list visits,
from 16,648 to 2,081 dict rebuilds, and from 264 to 33 list rebuilds. Callback
count and order are unchanged.

These measurements only support continuing the experiment. The sample count
is small, the fixture uses exact built-in containers, and no memory allocation
or real Pydantic/Docling workload is measured. The raw samples and counters are
in [results-ci-smoke.json](results-ci-smoke.json); see the [workflow run](https://github.com/measort/LensPy/actions/runs/46833799193).
