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

## Semantic contract

For each operation, callbacks run in depth-first traversal order. Operations
run in declaration order. Thus the callback event order matches applying each
operation sequentially to the current immutable result, provided paths are
fixed-shape and pairwise disjoint except for exact duplicate paths.

Exact duplicate paths see the result of the preceding operation at that focus.
The original input is never mutated. If every callback returns its input by
identity, the original root is returned by identity. Unmodified branches remain
shared.

A callback exception stops the current execution immediately. No reconstruction
is attempted after a callback fails. As with ordinary immutable local updates,
there is no rollback for external side effects performed by callbacks.

## Run

    python -m unittest -v
    python benchmark.py --samples 7 --iterations 10 --output results.json

The benchmark reports preparation separately from execution, checks output
equivalence before timing, and includes traversal and rebuild counters. Results
are workload-specific and should not be generalized to Pydantic or arbitrary
Python models.

## Relationship to LensPy

LensPy's existing Patch already builds a shared address tree for a finite set
of disjoint, statically addressable edits. This experiment adds a distinct
Each edge and tests dynamic focus enumeration. It does not change or replace
Patch, Traversal, or any public API. A later experiment can compare this
prototype with the existing PTraversal fast runner and determine whether the
trie is worth integrating.
