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

## Linux CI results

The first measured host was GitHub Actions Ubuntu x86-64, CPython 3.12.16.
The benchmark used 9 samples and 100 executions per sample. All figures below
are median microseconds.

| Description depth | Rendered chars | Baseline repeated bind | Optic-cached repeated bind | Change |
|---:|---:|---:|---:|---:|
| 1 | 14 | 4.437 | 4.661 | 5.1% slower |
| 3 | 52 | 5.663 | 5.069 | 10.5% faster |
| 8 | 147 | 9.248 | 6.482 | 29.9% faster |
| 16 | 304 | 14.880 | 8.410 | 43.5% faster |
| 24 | 311 | 16.912 | 10.014 | 40.8% faster |

The cache is not free on first access. Binding a previously unrendered optic
was 1.10, 1.15, 1.12, 1.11 and 0.72 µs slower than the baseline at depths
1, 3, 8, 16 and 24 respectively. When the same optic is rebound, the warm
savings are 0.22 µs worse at depth 1, then 0.59, 2.77, 6.47 and 6.90 µs.
The measured break-even is therefore approximately three total binds at
depth 3, two at depths 8–24, and no break-even at depth 1.

Cold construction plus one binding was also slower with the candidate:
7.806 vs 8.942 µs at depth 1, 20.215 vs 21.295 µs at depth 3,
50.845 vs 51.864 µs at depth 8, 98.284 vs 98.758 µs at depth 16,
and 140.940 vs 141.817 µs at depth 24. This is expected: a fresh optic
cannot reuse a prior rendering. The candidate should be evaluated for
retained optics with repeated bindings, not one-shot optic construction.

The isolated preparation phases help explain the result. At depth 16,
Description rendering took 7.30 µs, compared with 4.12 µs for recipe
preparation, 2.02 µs for callable naming and 1.29 µs for Update construction.
At depth 24, rendering took 7.93 µs. Thus description rendering becomes a
material share of binding cost for deep composed optics. The already-bound
Update hot path was measured separately and does not depend on this cache.

A tracemalloc probe retained 5,000 depth-8 optics, then rendered each one.
The additional retained allocation was 953,954 bytes (about 191 bytes per
rendered optic); peak delta was 956,533 bytes. The candidate optic's shallow
size was 72 bytes. This probe measures the retained strings after caching,
not the one-slot object-size delta against the previous class layout.

### Interpretation and limits

The data supports an optic-local cache only when the same optic object is
bound repeatedly and its description is sufficiently deep. It is a regression
for shallow one-step optics and for cold construct-and-bind workloads. The
cache also retains approximately 191 bytes per rendered depth-8 optic in this
fixture, so applications retaining very large numbers of optics must account
for that cost.

The benchmark currently measures Linux only. It does not compare a
Description-node cache implementation directly, and it does not include a
free-threaded CPython build. Concurrent first access passed under the tested
GIL-enabled CPython runtime; duplicate rendering is permitted, but free-threaded
behavior remains to be verified.

Raw Linux samples and phase timings are in
[results-st4-ci.json](results-st4-ci.json); see the
[Linux workflow run](https://github.com/measort/LensPy/actions/runs/46850983494).

## Windows CI results

The second host was GitHub Actions Windows Server 2025, CPython 3.12.10,
AMD64. It used the same 9-sample, 100-execution benchmark configuration.

| Description depth | Rendered chars | Baseline repeated bind | Optic-cached repeated bind | Change |
|---:|---:|---:|---:|---:|
| 1 | 14 | 3.767 | 3.908 | 3.7% slower |
| 3 | 52 | 7.003 | 7.196 | 2.8% slower |
| 8 | 147 | 8.644 | 5.595 | 35.3% faster |
| 16 | 304 | 13.731 | 7.308 | 46.8% faster |
| 24 | 311 | 16.448 | 9.072 | 44.8% faster |

The first bind on an unrendered, already-constructed optic was 0.85–1.06 µs
slower for the candidate. At depths 1 and 3 the repeated warm binding remained
slower, so there is no break-even in this benchmark. At depths 8–24 the warm
savings were 3.05, 6.42 and 7.38 µs; the candidate recovers its first-bind
cost by the second total bind.

The phase measurements tell the same story as Linux. Windows Description
rendering took 3.61 µs at depth 8, 7.14 µs at depth 16 and 8.12 µs at depth
24. Recipe preparation remained 2.21, 3.92 and 5.66 µs respectively.
Callable naming was about 1.73 µs and Update construction about 0.98 µs.
Prebound Update execution was not affected by description caching.

The 5,000-optic depth-8 memory probe retained 953,946 additional bytes
(about 191 bytes per rendered optic), with a 956,541-byte peak delta. This is
within 8 bytes of the Linux retained delta and indicates the string retention
cost is similar across these two runtimes.

### Cross-platform conclusion

Both hosts show the same threshold: the optic-local cache is not useful for
shallow descriptions, but materially reduces repeated binding cost once
composed paths reach approximately eight structural steps. At depths 16–24,
the repeated binding reduction is around 41–47% across the two hosts.

The exact depth-3 result differs by host (Linux measured a 10.5% reduction;
Windows measured a 2.8% increase), so the threshold should not be treated as a
universal constant. The more robust predictor is the measured cost of rendering
the retained description relative to recipe preparation and binding overhead.

Raw Windows samples are in
[results-st4-windows.json](results-st4-windows.json); see the
[Windows workflow run](https://github.com/measort/LensPy/actions/runs/46851414654).

## Status

The optic-local candidate passed the ST-4 semantic tests, the complete
repository runtime suite, typing, distribution, Python 3.12–3.15 package
checks and the pinned FastAPI application on the measured revisions. The
Windows runtime tests and benchmark also passed; its artifact-upload step was
initially misconfigured, and the corrected workflow is being rerun.

The implementation remains an isolated research change on the ST-4 branch;
no public API is added and main is unchanged.
