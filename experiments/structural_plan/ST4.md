# ST-4 · Preparation reuse and cache boundaries

## Research question

ST-3 found that pre-rendering optic descriptions reduced callback-binding time
without changing the fast runner. This experiment asks where the rendered
string should live and whether the saved work justifies the retained memory.

The candidate implementation adds one lazy cache slot to each writable optic.
The cache is populated by the first operation that needs the optic description
(modify, set, async/checked update preparation, patch-edit preparation, or repr).
It stores only the default bounded rendering. The persistent Description tree
remains immutable and its arbitrary render(limit=...) behavior is unchanged.

## Why cache on the optic?

Three locations were considered:

- **Description node:** reusable by all consumers, but adds cache state to
  every node in the persistent description tree, including nodes never
  rendered as roots.
- **Optic:** one cache slot per retained writable optic; aligns the cached
  value's lifetime with the object repeatedly used by modify.
- **Global cache:** avoids per-object state but requires identity keys, weak
  references or explicit eviction and introduces cross-object lifecycle
  management.

ST-4 tests the optic-local choice first. It does not claim it is globally
optimal; the memory measurements and workload profile decide whether it is
worth keeping.

## Semantics

- Cache only the default Description.render() output (limit=16).
- Do not mutate the persistent Description tree.
- Composition creates a new optic and therefore a new empty cache.
- The cache contains only an immutable string; it never captures callbacks,
  source objects, Update instances, or execution state.
- Concurrent first access may duplicate deterministic rendering. Each racing
  thread stores the same immutable result; no partially built shared buffer
  is published.
- Non-default Description.render(limit=...) remains uncached and unchanged.
- Update execution, callback order, exception timing, and fast/reference
  runners are not modified.

The implementation adds a slot to writable optics. The slot exists even if
the optic is never rendered; the string allocation happens only on first use.
This tradeoff is measured separately from the binding-time improvement.

## Differential tests

tests/test_repr_boundaries.py checks that one rendering is reused across
repr and repeated update binding, that composed optics have independent
caches, that non-default render limits are unaffected, and that concurrent
first access returns consistent descriptions.

experiments/structural_plan/test_st4.py compares the cached implementation
with the pre-ST-4 modify path for Update repr, callback order, output,
source preservation, composition, missing fields, and concurrent binding.

## Benchmark

benchmark_st4.py compares:

1. the pre-cache modify implementation reproduced from prepare_update,
   Description.render, callable_name, and Update construction;
2. the candidate optic.modify with a primed optic-local cache;
3. cold construction plus one binding, where neither path can reuse a prior
   cache;
4. repeated execution of an already-bound Update, which should be unaffected.

It sweeps description depths 1, 3, 8, 16 and 24. A separate tracemalloc probe
retains 5,000 optics, then renders each description and measures the retained
allocation delta. The benchmark reports the platform and every sample.

## Status

Performance results are pending the dedicated CI run. No public API is added.
The implementation is an isolated candidate on the ST-4 branch and is not
merged into main.
