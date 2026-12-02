# Should LensPy merge the retained display cache?

**Recommendation: keep [PR #14](https://github.com/measort/LensPy/pull/14) in draft.** The tested application integrations retained field optics without calling synchronous `.modify()`, or retained Updates after binding their optics once. Both schedules produced zero display-cache hits. Their behavior gives a different answer to the merge question than a microbenchmark which repeatedly binds the same deep composite.

## What ran

The [controller](paired.py) extracts `src/lenspy` directly from the two Git objects under test. The original main is `becff4d7755fd21278a0d8d643e477cfae76e12c`; the candidate is `b7b8fda494252505404149880d9c931b5695ff0a`. Each pair uses the same interpreter, application dependencies, inputs and worker. After each execution the controller verifies that the imported LensPy modules belong to the selected tree. Both revisions must produce identical application checks for every pair.

These are existing first-party LensPy adaptations of upstream applications. The adaptations predate this study. The workloads replay their original optics and callback lifetimes. The observations concern these consumer paths; no production-traffic distribution or third-party deployment telemetry was available.

| Application | End-to-end boundary and checks |
| --- | --- |
| FastAPI full-stack template | HTTPX ASGI PUT to the real items router. Includes request parsing, JWT/ownership checks, ORM read, validation, commit, refresh and JSON response. Uses an in-memory SQLite transaction. Four shapes run separately: title, description, both, and empty. Alternating writes are checked against SQL events. Sixteen correctness cases cover success, errors, permissions and database recovery. The unchanged LensPy application patch keeps two field optics at module scope. [Application and pinned patch](../../benchmarks/realworld/README.md) |
| nbconvert 7.17.2 | Apply the existing clear-output patch and run the normal NotebookExporter on two full upstream notebooks, alternating files. One is an exporter fixture and one is a documentation notebook. Both contain 13 code cells. The boundary includes reading, parsing, running the preprocessing pipeline, validation and serialization to the returned notebook. Outputs are compared with the native exporter, with generated IDs normalized where absent from input. [Worker](nbconvert_worker.py) · [Integration](https://github.com/measort/lenspy-integration/tree/54547fea6f40c2e4386b1a4785b24f84231db97a/scenarios/nbconvert_lab) |
| Pydantic AI 2.77.0 | Execute the complete synchronous Agent graph with ProcessHistory on the pinned upstream message history. Two settings deltas must disappear before the local FunctionModel responds. The native projection is checked by serialized message contents and the original history is preserved. The provider executes in process; network inference latency is outside this replay. [Worker](pydantic_ai_worker.py) · [Integration](https://github.com/measort/lenspy-integration/tree/54547fea6f40c2e4386b1a4785b24f84231db97a/scenarios/pydantic_ai_lab) |

The notebook and agent workloads each measure two lifecycles: construct and use a new service for each operation, or keep one service configured across multiple inputs. New-service timing includes constructing the application object, its optics and its Updates. Retained-service timing begins after initial configuration and warmup. Neither lifecycle includes interpreter startup or dependency imports. FastAPI uses the original service lifetime for all four request shapes.

## How reuse and memory were counted

The [recorder](optic_profile.py) runs in a separate replay. It assigns each constructed optic a sequence number, including optics with zero bindings. For composition it records path length as the sum of both inputs' primitive steps, and tree height separately. It counts successful synchronous `.modify()` bindings and actual direct calls to the returned Update. Rebinding is the number of bindings on one instance after its first. Per-phase counts distinguish startup, warmup and work. In the candidate it observes cache transitions on the actual optic. FastAPI also counts uses of each retained field in `edit()`.

Snapshots run after a full garbage collection while the service holds its real state. The recorder retains integer identity records and never stores the application objects. A constructor refreshes the address-to-sequence mapping on address reuse. Each snapshot separates live optic shallow bytes, live directly bound Update shallow bytes, distinct cached string bytes and traced Python allocations originating in LensPy module files since the profiling window began. These measures overlap. The allocation trace excludes earlier allocations and allocations originating in the framework or interpreter. It measures a post-GC point in the service lifecycle, not process RSS. Positive controls on both source trees exercise a deeper composite, two independent bindings, repeated Update calls, true cache hits and release of the last reference.

## Timing and interpretation

Twelve paired fresh processes per revision comparison use balanced, shuffled AB/BA order on each host. SQL probes, profiling, allocation tracing and explicit garbage collections are outside the timed application operations. Each reported sample is a batch mean. Changes and uncertainty bounds are computed on the **paired** candidate/main ratios, so the paired percentage can differ from the ratio of the separately reported medians. Intervals are order-statistic intervals for the median with 96.14% nominal coverage for 12 independent pairs from a common continuous distribution. They are descriptive on these hosts; there is no multiple-comparison correction across scenarios. The four HTTP request types have no invented traffic weights.

### FastAPI requests

Each arm executes 32 requests per shape per timing pair after eight warmups. In the separate usage replay each of the two actual field optics receives **64 edits** across the measured request batches (single-field and both-field requests). All 128 field uses go through `edit` and `patch`. Both optics have path length and tree height one. They receive zero synchronous `.modify()` calls. On both hosts the two live optics occupy 128 shallow bytes on main and 144 on the candidate, with zero cached string bytes. At the post-route snapshot the measured allocations originating in LensPy files were 2,182 → 2,198 bytes on Linux and 2,034 → 2,050 on Windows.

| Request | Linux main → candidate, ms | Paired change [interval] | Windows main → candidate, ms | Paired change [interval] |
| --- | ---: | ---: | ---: | ---: |
| Title | 3.208 → 3.267 | +3.1% [−0.4, +9.2]% | 5.477 → 5.389 | −1.0% [−22.0, +1.5]% |
| Description | 3.055 → 3.149 | +3.4% [−0.4, +9.0]% | 5.709 → 5.394 | −7.9% [−14.7, +2.3]% |
| Both | 3.082 → 3.226 | +5.3% [−0.9, +10.2]% | 5.691 → 5.202 | −6.6% [−13.0, −2.3]% |
| Empty | 2.663 → 2.681 | +1.1% [−3.1, +7.1]% | 5.067 → 4.870 | −4.8% [−10.3, +4.2]% |

The Windows two-field interval favors the candidate in this run; Linux moves in the opposite direction. An earlier Windows timing pass before adding the final allocation census also moved in the opposite direction (+5.0% paired). The four archived reports use the final profiling protocol. No FastAPI timing difference can represent saved recurring display renders on this route because the modified method is never called. [Windows raw](results/fastapi-windows.json) · [Linux raw](results/fastapi-linux.json) · [Producing CI job](https://github.com/measort/LensPy/actions/runs/46866307923)

### Full notebook export

Windows CPython 3.12.13 exported 16 notebooks per lifecycle and timing process after two warmups. In the independent usage replay, across both lifecycles and their warmups, **19 distinct primitive lenses each bound exactly once**. The retained preprocessor made 208 direct Update calls during the 16 measured exports (13 per notebook), plus 26 during warmup. It retained one 56-byte Update, zero live optics and zero cached strings. The steady snapshot attributed 550 live bytes to allocations in LensPy on both revisions.

| Lifecycle | Main → candidate, ms/export | Paired change [interval] |
| --- | ---: | ---: |
| New exporter per notebook | 288.004 → 287.299 | +0.3% [−3.2, +7.7]% |
| Reuse configured exporter | 277.484 → 281.220 | +0.9% [−1.2, +6.7]% |

The source notebooks have 15 and 40 cells, respectively. The first has 12 outputs to clear and the second already has zero. Both exercise the clear-output callback. Thousands of cell-level executions across timing processes do not create further bindings of the same optic. [Notebook samples, checks and profiles](results/nbconvert-windows.json)

### Agent history projection

Windows CPython 3.13.5 ran 16 complete requests per lifecycle and process after two warmups. The usage replay created **38 distinct primitive lenses** across both lifecycles. Each bound once. On the retained Agent, its two Updates ran 48 and 16 times during measured requests, plus six and two warmup calls, respectively. Only the two Updates survived at steady state. They occupied 112 shallow bytes on both revisions, and LensPy-attributed traced allocations were 1,247 bytes on both. There were zero live optics and zero cached display bytes. The same native projection, provider input contract and preserved source history were independently verified on both revisions.

| Lifecycle | Main → candidate, ms/request | Paired change [interval] |
| --- | ---: | ---: |
| Construct Agent and run | 4.840 → 4.641 | −1.6% [−27.4, +15.6]% |
| Reuse configured Agent | 4.399 → 4.199 | −3.6% [−16.1, +12.2]% |

These intervals span both faster and slower requests. In particular, in the retained-service phase the application makes four Update calls per request and zero bindings. [Agent samples, checks and profiles](results/pydantic-ai-windows.json)

## Merge decision

The Windows usage replays observed 59 distinct optics, all one step deep. In aggregate there were 57 first bindings, **zero repeated bindings**, and 612 direct executions of their Updates including warmups. The Linux FastAPI replay independently reproduced its two field optics and zero bindings. This explains why the measured application paths cannot realize the warm-binding savings from [the earlier deep-composite experiment](https://github.com/measort/LensPy/pull/13).

The candidate has a measurable footprint even when its cache is empty: the FastAPI route pays 16 retained bytes for its two fields. The other services retain only Updates and incur no steady-state slot or display-string charge in these replays. For the merge decision the important evidence is the missing reuse opportunity, rather than the absolute size of a 16-byte cost. Keep main's behavior and leave #14 open. A later application trace with retained composite optics and repeated synchronous binds would justify reassessing this decision using that application's complete operation and live object graph. No conclusion about general BinderP follows from these workloads.

The benchmark implementation is `823af468b28cd8a9d304e449acbe4c1bf24f56a3`. The hosted run verified the Linux FastAPI measurements and both revision-specific profiler controls. The three Windows datasets were measured sequentially with the pinned upstream environments; nbconvert and Pydantic AI were verified locally using the private integration lab. [Measurement CI](https://github.com/measort/LensPy/actions/runs/46866307923) · [Package CI](https://github.com/measort/LensPy/actions/runs/46866307646)

## Reproduction

The FastAPI checkout, Python version and locked dependency command are pinned by the [measurement workflow](../../.github/workflows/application-reuse.yml). For the other two workloads use the Python environments and locks in the [integration checkout](https://github.com/measort/lenspy-integration/tree/54547fea6f40c2e4386b1a4785b24f84231db97a). The nbconvert worker reads the two notebook files from upstream Git commit `3793bf8574408dc6c38266b8c9a80be015285386`. Point `NBCONVERT_CHECKOUT` to that Git repository when it is outside the integration checkout's sibling `nbconvert-source` directory. The lab and fixture hashes are validated before sampling.

From the research checkout with both LensPy commit objects available:

```sh
python experiments/application_reuse/paired.py --worker experiments/application_reuse/fastapi_workload.py --python /path/to/fastapi/.venv/bin/python --upstream /path/to/fastapi --pairs 12 --requests 32 --warmup 8 --output fastapi.json
python experiments/application_reuse/paired.py --worker experiments/application_reuse/nbconvert_worker.py --python /path/to/lab/scenarios/nbconvert_lab/.venv/bin/python --upstream /path/to/lab --pairs 12 --requests 16 --warmup 2 --output nbconvert.json
python experiments/application_reuse/paired.py --worker experiments/application_reuse/pydantic_ai_worker.py --python /path/to/lab/scenarios/pydantic_ai_lab/.venv/bin/python --upstream /path/to/lab --pairs 12 --requests 16 --warmup 2 --output pydantic-ai.json
```
