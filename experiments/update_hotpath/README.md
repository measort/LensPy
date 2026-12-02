# Repeated Update execution in nbconvert and Pydantic AI

[PR #15](https://github.com/measort/LensPy/pull/15) observed one binding followed by 13 calls on each notebook export and four calls on each short Agent request. This experiment measures those calls and the complete operations that contain them.

**Decision.** Keep LensPy's public `Update` and FastP execution unchanged. Faster cell and message helpers did not produce a reproducible end-to-end improvement. A separate nbformat 5.10.4 opportunity did: retaining one compiled relaxed schema cut complete notebook export time by 93–95% with the original public Update still active. Investigate that specialization at the nbformat validator boundary. The measured prototype is scoped to two pinned schemas, one sequential exporter, and the default fastjsonschema 2.22.3 compiler.

## How much time belongs to the Update?

| Application hot boundary | Public Update | Existing FastP functions | Handwritten | Additional control |
| --- | ---: | ---: | ---: | ---: |
| nbconvert, changed cell | 4.84 µs | 4.39 µs | 2.84 µs | 4.39 µs, hand-wired getter/callback/setter |
| nbconvert, unchanged cell | 1.66 µs | 1.65 µs | 0.64 µs | 1.59 µs, hand-wired getter/callback/setter |
| Agent processor, short edited history | 11.07 µs | 10.56 µs | 9.34 µs | 9.59 µs, upstream fixed policy |
| Agent processor, short clean history | 3.09 µs | 2.58 µs | 1.96 µs | 1.19 µs, upstream fixed policy |
| Agent processor, 50-message sensitivity | 90.43 µs | 82.34 µs | 73.07 µs | 58.03 µs, upstream fixed policy |

On the notebook's changed cells, reading the focus took 0.51 µs, clearing its fields took 0.64 µs, and putting it back took 2.94 µs. On clean cells the corresponding probes took 0.52, 0.64 and 0.34 µs. FastP already executes the direct three-function composition. The handwritten helper avoids two focus tuples and redundant field operations. Its paired hot-cell changes were −43.0% [−47.6, −32.0]% and −63.2% [−66.3, −58.3]%. Multiplying the measured differences by the observed call mix projects savings of **26.5 µs** on the exporter fixture and **13.0 µs** on the documentation notebook. The public clear calls account for an estimated 0.018% and 0.007% of the two full operations. These estimates combine separate measurements; the second notebook supplies the single-clean-cell cost for the first.

On the short edited history, running the part rules and flat-map on all six parts took 1.95 µs, and independently reconstructing the two changed messages from prepared parts took 5.57 µs. The direct stages have separate clocks and ready-made inputs. Their times should not be added as a partition. The generic handwritten projection saved 1.49 µs on the short edited history and 18.57 µs on the 50-message case. Replacing just the public calls with their FastP functions projected 0.57 and 11.91 µs of savings respectively. [Budget calculation](breakdown.py)

| Complete retained operation | Public median | Generic handwritten vs public, paired | Other relevant paired contrast |
| --- | ---: | ---: | ---: |
| Export fixture with changed cells | 332.10 ms | −6.85% [−9.56, −0.28]% | FastP +1.86% [−10.35, +11.45]% |
| Export clean documentation notebook | 318.38 ms | −2.69% [−8.39, +12.07]% | Hand-wired composition −5.71% [−11.79, −0.82]% |
| Agent, short edited history | 5.29 ms | +0.07% [−9.09, +13.96]% | Fixed policy −2.03% [−8.23, +17.94]% |
| Agent, short clean history | 5.22 ms | +0.63% [−8.82, +6.27]% | Fixed policy +2.50% [−10.13, +24.15]% |
| Agent, 50-message sensitivity | 7.23 ms | −3.62% [−12.14, +19.29]% | Fixed policy +4.67% [−12.31, +11.71]% |

The apparent whole-export gain on the changed notebook is roughly three orders of magnitude larger than the cell savings. The clean notebook also appears faster with a hand-wired function that runs exactly the same getter, callback and setter. These two signals prompted the held-out crossover below. For the Agent the observed hot share of the whole request was 0.21%, 0.06% and 1.28%. Even on the length sensitivity the fixed policy saved an estimated 31.3 µs, or 0.45% of a request. None of the Agent end-to-end intervals establishes a gain.

## Where the complete operation spends time

Separate instrumented replays measured enclosing stages on the same request. In six exports per file, the default nbconvert pipeline called post-filter validation eleven times, including checks after disabled preprocessors. Each check compiled a relaxed JSON Schema. The compiler alone took a median 375.5 ms out of a 394.7 ms instrumented fixture export and 341.1 ms out of a 369.7 ms documentation export. The 13 public updates totaled 0.111 and 0.039 ms respectively, including probe overhead. Reading and writing each took roughly 1–2 ms. These clocks came from a separate run. [Raw notebook stages](results/nbconvert-stages-windows.json)

On the short edited Agent request, the median `ProcessHistory.before_model_request` span was 622 µs, including 27 µs inside the prepared projection on its worker thread. `FunctionModel.request` took 396 µs, including 17 µs inside the local provider. The instrumented complete request took 6.15 ms. The long sensitivity produced 769 µs for the hook and 124 µs in its projection, in an 8.00 ms request. Awaited spans include scheduling, dispatch and the observer. Changing the execution thread would change the contract for a general synchronous callback. [Raw Agent spans](results/pydantic-ai-stages-windows.json)

## Same-exporter confirmation and a separate optimization

After seeing the first timing signals we used a new seed and 15 fresh processes. Each process interleaved five implementations on the **same retained exporter**, one randomized balanced order and its reverse for each file. An A/A arm uses the identical public Update object. A second control calls the same three functions by hand. A third runs the fused handwritten cell helper. Only the fifth arm changes validation compilation, while keeping the original public Update. Each of the 300 measured exports was compared with the native output digest. The independent unit is the process. The cold column times an additional export per file per process with an initially empty candidate cache and a warmed exporter.

| Held-out export | Public | Identical A/A vs public | Fused handwritten vs public | One compiled schema, cold / warm | Warm reuse vs public |
| --- | ---: | ---: | ---: | ---: | ---: |
| Changed fixture | 305.92 ms | +1.04% [−0.16, +3.01]% | +1.15% [−1.18, +2.52]% | 42.50 / 15.04 ms | **−94.99% [−95.32, −94.78]%** |
| Clean documentation notebook | 297.68 ms | +5.10% [−6.99, +8.19]% | +2.08% [−4.43, +6.26]% | 45.51 / 20.25 ms | **−93.35% [−93.51, −92.10]%** |

The hand-wired control changed by +1.23% [−3.29, +4.49]% and +0.66% [−3.37, +6.79]%. The first run's apparent whole-export effects disappeared on the shared exporter. Compilation reuse won in all 15 blocks on both files. With 15 blocks, the pointwise median intervals use the 4th and 12th ordered effects (96.5% nominal coverage). [Held-out raw exports and failure checks](results/nbconvert-crossover-windows.json)

**What the prototype retains.** nbconvert calls `nbformat.validate(..., relax_add_props=True)` after each of its 11 preprocessors. On the pinned stack that reloads and relaxes the schema, creates a fresh validator wrapper, and compiles it again. The prototype preserves those calls, validation order, and nbformat's own strict/relaxed registry behavior. At the compilation step it compares the complete ordered JSON to the cached key. Only the two fingerprinted bundled schemas with local references and default compile arguments are eligible. Changes to data, options, key order or schema content still go through ordinary validation or compilation as appropriate. No notebook is retained. [nbconvert validation loop](https://github.com/jupyter/nbconvert/blob/3793bf8574408dc6c38266b8c9a80be015285386/nbconvert/exporters/exporter.py#L345-L356) · [nbformat validator construction](https://github.com/jupyter/nbformat/blob/60b6151fedcbdc9f137fb2d223eeb10c935a8378/nbformat/validator.py#L69-L98) · [Prototype](schema_compile.py)

Each cache had one miss and 32 hits in three exports, with 11 validation-stage compiler requests per export. The retained key is 10,563 or 10,862 bytes. Its 17 or 18 generated functions hold 30,416 or 31,648 shallow bytes of code objects on this CPython build. These sizes omit other reachable Python objects and do not measure incremental process memory; nbformat's own last validator can already reference the same function. Each fixture started with a fresh cache. Alternating schema versions evicts the single entry, so the first subsequent use pays compilation again. Within one export the remaining ten uses still benefit. Scoped activation happens outside the export timer.

The differential checks exercise two valid and three invalid documents, warnings, exception content and paths, input mutation, schema changes, compile options, schema order, eviction, and fresh validator wrappers. An invalid notebook created by an intermediate filter raised the same exception at the same path and stopped before the next filter in both exporters. A separate strict→relaxed→strict sequence checks registry behavior across schema versions. The research patch temporarily intercepts one module reference in an isolated process. Concurrent activation, codec combinations beyond these pinned versions, and a production nbformat implementation require separate work.

## What ran

| | nbconvert 7.17.2 | Pydantic AI 2.77.0 |
| --- | --- | --- |
| Real entry point | Reused `NotebookExporter.from_filename`, through reading, preprocessing, validation and serialization | Reused `Agent.run_sync` with synchronous `ProcessHistory` and a local `FunctionModel`, through to the returned answer |
| Input | Two upstream notebooks. The exporter fixture changes 12 of its 13 code cells. The documentation notebook leaves all 13 unchanged. | The upstream history with two settings deltas, its already-clean projection, and a length sensitivity assembled from 24 repetitions of those three-message histories |
| Hot boundary | One bound update on an actual code cell captured at the exporter's clear-output stage. Samples rotate through the changed or unchanged cells. | One processor call on the actual list captured at the capability. It visits 4, 4 and 50 messages and rebuilds 2, 0 and 12, respectively. The 72-message input undergoes framework normalization before the capability. |
| Direct controls | The exact bound FastP function, hand-wired `put(source, body(get(source)))` using its original callbacks, and a handwritten immutable clear helper without intermediate focus tuples | The same two bound FastP functions with only the public calls bypassed, the lab's handwritten generic processor, and the installed library's projection for the fixed drop-deltas/keep-empty policy |

**Semantics.** The notebook worker checks source, unchanged cell, resources and nested-object identity, live configuration changes, absent and null metadata, and exceptions on missing required fields. The original handwritten patch can accept a missing execution count and retain null metadata on rebuild. The timed handwritten helper reads the required fields eagerly and applies the LensPy removal policy. Both reference exporters independently produce the same complete notebooks on valid input. Canonical output digests ignore generated cell IDs only where the original notebook had none. The ordinary upstream mutating implementation supplies an output oracle.

The Agent worker checks full serialized projected messages against the upstream oracle, preserves the caller's input, and compares the ordered content actually received by the model and returned in the run history. The three generic arms also check callback order, equal-valued distinct objects, expansion, deletion and the exact exception object/short-circuit. The native arm accepts the one fixed policy. Its implementation can skip callbacks or irrelevant message families, so its timings apply only to that policy. All four arms retain the same synchronous capability and use the same executor and graph. `ProcessHistory` writes back to the Agent's history, which is observable even when a provider independently strips deltas.

**Design.** The controller archives main `becff4d7755fd21278a0d8d643e477cfae76e12c` and verifies where every LensPy module came from. The benchmark harness commit is `d84ea5b5d0bb94092763960047916a05e90ab8fe`. Each application runs in 12 blocks of four fresh processes. Every lane occupies each time position once per four blocks. Each process prepares its exporter or Agent and its bindings before measurement. The Windows workloads run sequentially on one Intel Core i5-12400. The notebook uses CPython 3.12.13 and the Agent CPython 3.13.5. Two warmups precede each timed boundary. Every notebook lane times four exports per fixture per block and about 30,000 cell calls per shape. Every Agent lane times 32 requests and 4,000 processor calls per input per block. No per-call timers, tracing or semantic oracle sit inside the complete-request timers.

Tables report medians of per-process averages. Paired percentage changes use `100 × (alternative / public − 1)` within each block, so negative values favor the alternative. Brackets give the 3rd and 10th ordered effects out of 12, a pointwise 96.1% median interval under independent blocks with a common continuous median. The same host ran all blocks. Adjacent blocks can share system noise, and comparisons across cases are exploratory.

## Reproduction

Source objects, upstream revisions, dependency versions, hashes, checks and per-block nanoseconds are in the [notebook data](results/nbconvert-windows.json) and [Agent data](results/pydantic-ai-windows.json). Replaying uses the [integration lab](https://github.com/measort/lenspy-integration/tree/54547fea6f40c2e4386b1a4785b24f84231db97a), its frozen application environments, and a checkout containing [nbconvert's pinned revision](https://github.com/jupyter/nbconvert/tree/3793bf8574408dc6c38266b8c9a80be015285386). Pydantic AI's source and extracted fixture identify [upstream 435f94c](https://github.com/pydantic/pydantic-ai/tree/435f94ca8864c5d7dea257b130b10744a64bf3ab). The default notebook checkout is `nbconvert-source` beside the integration repo. Set `NBCONVERT_CHECKOUT` to use another location. Run the two commands sequentially from this research checkout.

```sh
python experiments/update_hotpath/paired.py --worker experiments/update_hotpath/nbconvert_worker.py --python /path/to/lab/scenarios/nbconvert_lab/.venv/bin/python --upstream /path/to/lab --lanes public residual matched handwritten --blocks 12 --hot-iterations 30000 --operations 4 --warmup 2 --output experiments/update_hotpath/results/nbconvert-windows.json
python experiments/update_hotpath/paired.py --worker experiments/update_hotpath/pydantic_ai_worker.py --python /path/to/lab/scenarios/pydantic_ai_lab/.venv/bin/python --upstream /path/to/lab --lanes public residual handwritten native --blocks 12 --hot-iterations 4000 --operations 32 --warmup 2 --output experiments/update_hotpath/results/pydantic-ai-windows.json
/path/to/lab/scenarios/nbconvert_lab/.venv/bin/python experiments/update_hotpath/nbconvert_crossover.py --upstream /path/to/lab --blocks 15 --output experiments/update_hotpath/results/nbconvert-crossover-windows.json
/path/to/lab/scenarios/nbconvert_lab/.venv/bin/python experiments/update_hotpath/nbconvert_stages.py --src src --upstream /path/to/lab --operations 6 --warmup 2 --output experiments/update_hotpath/results/nbconvert-stages-windows.json
/path/to/lab/scenarios/pydantic_ai_lab/.venv/bin/python experiments/update_hotpath/agent_stages.py --src src --upstream /path/to/lab --operations 24 --warmup 4 --output experiments/update_hotpath/results/pydantic-ai-stages-windows.json
python experiments/update_hotpath/audit.py
python experiments/update_hotpath/breakdown.py
```

The crossover harness commit is `1ca0238968f7e143a5b5c88f2525f261ba976867`. The notebook stage file records library and LensPy source provenance; it lacks an independent hash of its own stage script. The hosted evidence check validates the recorded Windows runs against Git and recomputes the statistics. A second Linux job replays the compilation experiment using the pinned public upstream nbconvert and its native clear-output filter; it saves its raw exports as the `public-nbconvert-schema-linux` artifact. Repeating the two LensPy integration workloads requires access to the integration lab. These are controlled replays of existing application adaptations. Production traffic, provider network latency and deeper user-defined optics are outside the measurements. [Hosted workflow](../../.github/workflows/update-hotpath.yml)
