# ST-4 follow-up on Description cache placement

For callers that repeatedly bind a retained writable optic, the optic-local cache
in [draft #10](https://github.com/measort/LensPy/pull/10) earns its slot. A lazy
slot on every Description node costs more to build and store. That second design
serves a different caller as well: repeated *direct* default renders of the same
Description root. The evidence here is from synthetic display trees. See
[the original ST-4 study](ST4.md) for complete update binding on Linux and
Windows and the adjacent BinderP study for catalog sessions.

## Windows measurements

The local run used CPython 3.12.13 on Windows AMD64, seven rotated rounds, 24
fresh trees per cold sample and depths 1, 8, 32 and 128. The following depth-8
medians distinguish an isolated display read from an entire new-tree session.
All lanes use the same 15-node left-associated tree and the same prebuilt labels.
Each holder models only the display fields. The optic lane calls the exact
`_Writable._render_description` implementation stacked from #10.

| Display policy | Construct tree + holder, µs | First default read, µs | Warm read, ns | Construct + 10 reads, µs |
| --- | ---: | ---: | ---: | ---: |
| Uncached | 6.23 | 3.60 | 3,160 | 40.10 |
| Optic-local | 6.33 | 3.79 | 42 | 9.90 |
| Lazy per node | 10.15 | 4.14 | 113 | 16.20 |
| Eager at every node | 29.31 | 0.13 | 79 | 29.50 |
| External LRU, 128 roots | 6.40 | 4.37 | 73 | 10.10 |

The warm column averages calls 12–1,001 within each sample. The raw output also
records the second call, the next nine calls, direct limits 8/16/32, appending
to a warmed tree, and full sessions with 1/2/10/1,000 reads. At depth 128,
uncached warm reads took 16.14 µs. With a left-associated tree even a 16-label
limit can require descending the entire left spine. Re-rendering each node
eagerly during construction took 1,626 µs there, compared with 96 µs uncached.
The eager lane measures this particular implementation.

For 1,000 depth-8 display owners, tracemalloc measured the following retained
bytes. Labels were allocated before tracing and shared by all lanes. Dropping
owners and clearing the LRU were separate steps.

| Display policy | Built | Warmed | After owners dropped |
| --- | ---: | ---: | ---: |
| Uncached | 888,856 | 888,912 | 112 |
| Optic-local | 896,856 | 1,085,912 | 112 |
| Lazy per node | 1,008,856 | 1,197,912 | 112 |
| Eager at every node | 1,932,856 | 1,932,912 | 112 |
| External LRU | 888,856 | 935,656 | 154,376 |

The cache slot added 8 bytes per owner or 8 bytes per node according to its
placement. The lazy node and optic caches both retained one rendered root string
per holder, adding 189 bytes per tree beyond measurement bookkeeping. The LRU
kept 128 entire trees alive after their owners were dropped. The fixture also
measured 100 depth-8 owners and 10,000 single-node owners. Application memory
will depend on labels, retained prefixes and how often a root is rendered.

## Cache semantics and proposed core scope

- Cache only deterministic bounded display text. A normal `custom_lens` name
  becomes a canonical Description. Its user recipe still ran once at each
  `modify` in the differential test, including after `repr` warmed the display.
- A direct `render(limit)` must preserve Python comparison dispatch. An int
  subclass can change `len(parts) < limit` and raise on `limit == 16`. The
  node candidate checks for an exact int before selecting the default cache.
  Invalid labels still fail only when visited. Hostile string subclass hooks
  remain uncalled. Nondefault renders and composing after a render match the
  original persistent tree.
- A barrier forced four simultaneous cold misses on the node candidate and on
  an actual optic from #10. Each call finished with the canonical text, all
  four computed the result, and the subsequent hit reused the stored result.
  This verifies publication for this interleaving without requiring single
  execution on a miss. The original #10 thread tests had primed their optic
  with `repr` before workers arrived.
- Replacing the private `_description` with an active subclass gives a concrete
  boundary. The pre-cache path calls its `render` each time, whereas #10
  freezes the first response. Even an exact parent node can contain a subclass
  with active reads. The node candidate propagates eligibility from exact known
  children and preserves these reads on untrusted branches. The eager and LRU
  benchmarks admit only the generated passive fixture.

Keep the proposal to core independent of BinderP. Reuse #10's private lazy
slot on the retained writable optic for factory-built passive descriptions.
For direct construction with user-supplied display providers, leave render
dispatch intact. If supporting arbitrary private trees, the initial render
can check whether every visited node has canonical built-in behavior, and
store the string only after that check. Checking only the root misses active
descendants.

## Separate source candidate on main

The [core candidate](https://github.com/measort/LensPy/commit/ceacd877081b616e7f393ca109c21bc7e2ea4453)
implements just synchronous `modify` display memoization for the canonical
writable optic classes and exact passive composite display prefixes. It always
prepares the actual recipe first. A leaf, an active root renderer, an active
descendant visited by the default render, or an optic subclass takes the
ordinary display path. Direct render calls keep their existing comparison
semantics for every limit. A private slot outside dataclass state preserves
constructor parameters and positional serialization of prism fields.

Each [Windows sample](results-passive-display-local-windows.json) calls the
real public `modify` of either candidate or main (`becff4d`) in a separate
fresh CPython 3.12.13 process. Lane order alternated across nine samples of
150 operations; source files for both lanes are individually hashed in the
report. The table shows paired lane medians in µs, ordered **main → candidate**.

| Depth | Construct + first bind | First bind, existing optic | Warm bind, existing optic |
| --- | ---: | ---: | ---: |
| 1 | 7.44 → 7.53 | 5.42 → 4.88 | 4.88 → 4.70 |
| 8 | 45.58 → 46.21 | 10.37 → 13.53 | 9.47 → 5.84 |
| 32 | 148.82 → 155.51 | 22.19 → 27.39 | 20.82 → 11.66 |

Depths 8 and 32 recovered the measured cold penalty on the second bind,
using the median first-bind and warm-bind differences. Single-step optics
never populate the cache; differences there include measurement variation.
One-shot workloads pay for eligibility checking with no prior cached read
to reuse.

The actual retained object graph changes the memory interpretation. Each
leaf and composed optic grows from 64 to 72 shallow bytes. A depth-8 path
retains eight leaf optics and seven composition optics through the composed
recipes. The initial 1,000-path footprint grew from 9,184,856 to 9,304,856
traced bytes (**120 bytes per retained path**). After one bind per path the
candidate used 9,477,912 bytes versus 9,184,912 on main (**293 extra bytes per
path**, including the rendered string). The display-holder table above
isolates storage placement and omits those captured intermediate optics.

### Exact core candidate in CI

The final [standalone draft #14](https://github.com/measort/LensPy/pull/14) is at
`b7b8fda494252505404149880d9c931b5695ff0a`, based on
`becff4d7755fd21278a0d8d643e477cfae76e12c`. The second core commit
adjusts the helper import for strict Pyright. Both CI hosts compared these
exact revisions using the real public methods, in alternating fresh
processes. Each cell contains the median in µs on main → candidate.

| Depth and phase | Linux 3.12.16 | Windows 3.12.10 |
| --- | ---: | ---: |
| 1, warm bind | 6.78 → 6.91 | 3.38 → 3.38 |
| 8, construct + bind once | 63.29 → 67.67 | 28.58 → 30.40 |
| 8, first bind on a retained optic | 13.72 → 16.75 | 7.08 → 8.99 |
| 8, repeated bind | 13.36 → 8.58 | 6.76 → 4.29 |
| 32, first bind on a retained optic | 27.99 → 35.30 | 22.07 → 21.30 |
| 32, repeated bind | 26.92 → 15.77 | 14.35 → 8.35 |

On both hosts 1,000 depth-8 paths added 120,000 bytes before binding and
293,000 bytes after binding. At depth 8, one warm bind offset the initial
retained-optic penalty in the measured medians. The observed depth-32
Windows first-bind median had the opposite sign to Linux. The measurements
do not establish a portable cold cost for that case.

The stable cache scope, the expected recipe preparation effects and the
forced four-way cold race also passed on the actual candidate under CPython
3.14 with the GIL disabled. The candidate's package checks ran separately
on its own pull request. [Linux raw](results-passive-display-ci-linux.json)
· [Windows raw](results-passive-display-ci-windows.json)
· [Measurement, race and type checks](https://github.com/measort/LensPy/actions/runs/46863020547)
· [Candidate package checks](https://github.com/measort/LensPy/actions/runs/46863020935)

## Reproduction

```console
python -m unittest discover -s experiments/structural_plan -p test_st4_description.py -v
python experiments/structural_plan/benchmark_st4_description.py --samples 7 --iterations 24 --output description.json
python experiments/structural_plan/benchmark_passive_display.py --repo /path/to/core-candidate --samples 9 --iterations 150 --output core-display.json
```

The [raw Windows report](results-description-local-windows.json) contains all
phase samples and memory cases. The measured cache implementation came from
stack base `7fe075640c4f97f51a9d85ed23cf6eef3663e234`. Local timings were
taken with tracemalloc disabled, followed by independent traced memory cases.
The local stock 3.12 interpreter used the GIL.
