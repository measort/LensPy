# ST-4 follow-up · Indexed Binder and display placement

## Starting revisions

The live repository already contained three further drafts when this investigation started. This draft stacks its experiments on #12 so the previous interpreters, controls and raw samples can be reused. Its incremental diff contains no package implementation.

| Target | Head | Comparison | Head checks |
| --- | --- | --- | --- |
| main | `becff4d7755fd21278a0d8d643e477cfae76e12c` | Merge of #7 | [Package](https://github.com/measort/LensPy/actions/runs/46820537832) |
| [#8](https://github.com/measort/LensPy/pull/8) | `11a5c97658ea4246d4f74d650db78519beb9d3e1` | Main +31 commits, 13 files | [Package](https://github.com/measort/LensPy/actions/runs/46841266999) · [experiment](https://github.com/measort/LensPy/actions/runs/46841266996) |
| [#9](https://github.com/measort/LensPy/pull/9) | `74e8634938131eb52b0af3d940f22551465c6df0` | #8 +3 commits, 8 files and 2,573 added lines. Against main, 34 commits and 19 files | [Package](https://github.com/measort/LensPy/actions/runs/46845564910) · [experiment](https://github.com/measort/LensPy/actions/runs/46845564903) |
| [#10](https://github.com/measort/LensPy/pull/10) | `b3ac6d626c73f06d868f9472f459c753cc77dd21` | Optic-local display cache on #9 | [Package](https://github.com/measort/LensPy/actions/runs/46852171776) · [experiment](https://github.com/measort/LensPy/actions/runs/46852171784) |
| [#11](https://github.com/measort/LensPy/pull/11) | `bf2343ace434e56835f1212a76def2faa25d362d` | Fast-only Binder on #10 | [Package](https://github.com/measort/LensPy/actions/runs/46854550348) · [experiment](https://github.com/measort/LensPy/actions/runs/46854550396) |
| [#12](https://github.com/measort/LensPy/pull/12) | `7fe075640c4f97f51a9d85ed23cf6eef3663e234` | Backend-parametric Binder on #11 | [Package](https://github.com/measort/LensPy/actions/runs/46855853904) · [experiment](https://github.com/measort/LensPy/actions/runs/46855853817) |

All five prior PRs were open drafts. #8 and #9 had no submitted reviews or review threads. Each passed ten jobs on its head. The three #9 commits introduced the paths and walkers (`1e9471a78e6731f983a336bf35b0c2bd34591de8`), isolated display cost (`b38e1f534628505179e45129a97697289a2981df`) and recorded measurements (`74e8634`). The ST-3 closure and generated walkers extract string-keyed item/list paths from recipes. Both render display text in preparation and compose real Updates. Consulting their [Linux](results-st3-ci.json) and [Windows](results-st3-windows.json) samples, the display control alone reduced three-stage binding from 41.36 to 31.24 µs and 34.21 to 22.31 µs. ST-3's specialized hot walk took 299.52 / 246.97 µs versus ordinary FastP's 292.31 / 246.63 µs.

## Which arrows vary during composition?

Fix the leaf callback type `E = X → Y`. Write `P_E(U,V) = E → (U → V)`. For each particular callback `f`, evaluation `ev_f(p) = p(f)` gives an ordinary function arrow. Lifting any supported FastP operation pointwise commutes with this evaluation.

| Primitive | Required arrow transformation for fixed E |
| --- | --- |
| `dimap(l,r,p)` | For `l: S → U`, `r: V → T` and `p: P_E(U,V)`, construct `P_E(S,T)` by binding `p(f)` once, then composing `r ∘ p(f) ∘ l`. |
| `first(p)` | For every residual type `R`, lift `U → V` to `(U,R) → (V,R)`. The same residual object survives each call. |
| `right(p)` | For every `R`, map `Hit[U] \| Miss[R]` to `Hit[V] \| Miss[R]`. A miss carries its target through by identity and bypasses the callback. |
| `wander(w,p)` | Under the synchronous Identity applicative, a lawful walk takes a focus function `U → V` and maps `S → T`. Supply `p(f)` in that position. |

The seed at the leaf is `focus(f) = f`. An inner optic with indices `[A,B,X,Y]` first produces `P_E(A,B)`. The outer optic with indices `[S,T,A,B]` transforms that into `P_E(S,T)`. The original callback remains `X → Y` throughout. Induction on constructor composition gives the evaluation property for this fragment. A type change on one key of a homogeneous dictionary would leave other values at their old type, so the item primitive preserves its value type. Traversing every list element or rebuilding a target with an explicitly typed lens can change types.

The [interpreter](st4_binder.py) constructs the actual public `lens`, `prism`, `at_index`, `item` and `each_list` recipes and uses public optic composition. A construction witness preserves their four public indices through the package's erased recipe boundary. Optimized built-in methods delegate to FastP at bind time. Their hot residuals come from the package. The [type witnesses](st4_binder_types.py) check fundamental operations and actual compositions under mypy and Pyright. Python's erased core recipe and delegate signatures still require a trusted boundary.

## Effects and acceptance

A custom recipe can select key A when its body is exactly `abs`, and key B for any other body. It can do this deterministically, without side effects. Running it on the Binder seed selects B even if the eventual callback is `abs`. The [differential tests](test_st4_binder.py) reproduce the divergence against #12 and the ordinary update. A sufficient custom contract would also require parametric use of the algebra and body, plus stability and effect-free preparation. The new prototype admits only known constructor histories, including compositions of those histories. It rejects bare and mixed custom recipes before interpretation. Getters, puts, matchers, builders and focus callbacks still execute on the source at their ordinary positions.

The tests compare Lens + Lens, Lens + Traversal, Traversal + Lens, Prism + Lens and Prism + Traversal. They exercise genuinely different source, target and focus types, unmatched targets, ordering, late copies, empty lists, first exceptions, independent bindings, reentry and Update display. Fundamental operations also have direct tests through the function interpretation. Their laws are stated for the synchronous Identity update. Checked, asynchronous and arbitrary polymorphic walks need separate semantics.

There is a separate mutable-alias limit even for a trusted built-in. Both public FastP and BinderP return the original empty list for a type-changing `each_list(int, str)` update. A caller can append a string through the result typed as `list[str]`, then read that string through the original reference still typed as `list[int]`. The fully typed witness passes both static checkers and the differential test observes the alias. Type preservation of the indexed arrow at bind time and equality with ordinary execution do not prove soundness under subsequent mutation of aliased Python containers.

## Reproduction

Run these from the repository root on CPython 3.12 with the development dependencies installed. The benchmark programs load the branch source and accept an output file.

```sh
python -m unittest discover -s experiments/structural_plan -v
python -m mypy --strict --follow-imports=silent --python-version 3.12 experiments/structural_plan/st4_binder.py experiments/structural_plan/st4_binder_types.py
python -m pyright --project experiments/structural_plan/st4-binder-pyright.json
python experiments/structural_plan/benchmark_st4_description.py --output description.json
python experiments/structural_plan/benchmark_st4_indexed.py --output indexed.json
```

The [display study](ST4-description.md) compares five placements and forces concurrent first misses. The [execution benchmark](benchmark_st4_indexed.py) checks equality, sharing, source preservation and Update display before timing. It bills the experimental provenance handles to fresh Binder sessions, charges first render where it occurs and keeps fixture construction outside hot timing. The uncached control reproduces #9's modify body including its runtime cast on the newer object layout. The cached control calls the actual #10 method. The handwritten control has fixed paths and skips the Update/display protocol. The raw-runner diagnostic excludes naming, validation, Update construction and chaining. Memory trials trace Python allocations independently of time sampling.

## Measurements and decision

The measured head was `d77fd7798b8604213bb7382c54554eb17c343bcd`, with experiment code at `8d5233bd75bc62cb92ead09aeaa8b418c55903e2`. The fixture comprised one or 298 wheels from the same normalized lockfile as ST-3. Each time below is the median of eight rotated batch means, in µs. Preparation and binding cover all three optics. Each hot call starts from the same original 298-wheel document. Cell pairs give Linux CI (3.12.16) / Windows CI (3.12.10). [Linux samples](results-indexed-ci-linux.json) · [Windows samples](results-indexed-ci-windows.json) · [local Windows 3.12.13 samples](results-indexed-local-windows.json)

| Implementation | Prepare from cold retained optics | First bind after preparation | Repeated bind | Hot execution |
| --- | ---: | ---: | ---: | ---: |
| FastP, #9 display | — | 22.84 / 29.15 | 22.88 / 28.83 | 165.22 / 246.14 |
| FastP, #10 display | — | 23.24 / 29.65 | 17.30 / 21.14 | 165.50 / 245.80 |
| Indexed Binder | 15.38 / 19.04 | 14.42 / 17.67 | 14.28 / 17.09 | 197.08 / 245.41 |
| ST-3 closure | 11.51 / 14.58 | 12.47 / 14.53 | 11.95 / 14.33 | 217.12 / 277.41 |
| ST-3 specialized | 155.38 / 202.25 | 12.20 / 14.61 | 12.13 / 14.44 | 166.11 / 268.77 |
| Handwritten | — | 0.21 / 0.30 | 0.19 / 0.26 | 146.49 / 218.47 |

Public optic construction took 25.84 / 29.45 µs. With the trusted handles it took 29.02 / 33.80 µs. FastP requires no independent structural preparation; building its benchmark partial cost 0.15–0.20 µs. Directly constructing three source runners on a retained FastP took 3.02 / 4.08 µs, versus 2.51 / 3.44 µs with three prepared runners. This accounts for only part of the difference in complete Update binding, which also includes backend selection, validation, naming, casting and Update assembly. The display control isolates the rendering contribution.

| Measured new session, per execution | Uncached FastP | Cached FastP | Indexed Binder | ST-3 closure | ST-3 specialized | Handwritten |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 wheel, 1 profile × 1 use | 65.72 / 82.13 | 63.46 / 79.83 | 74.55 / 96.57 | 65.18 / 80.05 | 272.45 / 346.10 | 3.41 / 5.05 |
| 1 wheel, 4 × 1 | 34.92 / 45.07 | 30.05 / 38.64 | 31.33 / 38.78 | 27.76 / 34.00 | 80.39 / 101.89 | 2.27 / 3.37 |
| 298 wheels, 4 × 8 | 165.24 / 256.14 | 163.27 / 256.13 | 163.08 / 255.61 | 181.79 / 273.14 | 175.19 / 268.27 | 141.07 / 216.65 |

Local Windows repeated-binding medians were 27.60 / 20.42 / 15.61 µs for uncached FastP, cached FastP and Binder. Full hot calls took 230.75 / 232.00 / 233.87 µs. Linux CI showed wider variation for the Binder hot lane (eight rounds of approximately 170, 169, 165, 224, 165, 299, 336 and 232 µs). The slower Linux hot median belongs in the result. These timings do not establish its cause or a portable speed difference. The full-session Linux result used separate measured sessions.

Across three independent Linux tracemalloc trials, retaining 32 families with four bound profiles each took medians of 940,375 bytes for uncached FastP, 952,052 for cached FastP, 900,695 for Binder, 410,145 for closure, 430,494 for specialized and 48,128 for handwritten. The incremental living objects are different: the FastP control retains its optics, while the prepared lanes can release source optics after building residuals. The JSON also gives family-only retained memory, peak allocation and the corresponding Windows trials.

On the depth-8 display fixture, constructing a tree plus reading it ten times took 32.44 / 42.20 µs uncached, 9.75 / 11.75 with the optic-local slot, 12.92 / 15.85 with lazy nodes, 24.89 / 30.15 eager and 9.78 / 11.85 with the LRU. The LRU retains up to 128 roots after owners go away. The local 1,000-tree depth-8 fixture used 8,000 additional bytes before rendering with an optic slot, versus 120,000 with node slots. Both lazy approaches then retained about 189 bytes of rendered text per tree. [Linux display samples](results-description-ci-linux.json) · [Windows display samples](results-description-ci-windows.json)

Keep BinderP in research. The supported composition has a useful pointwise interpretation and saves repeated binding work. The measured setup cost and complete sessions do not support a public prepared-update API for this catalog. Optic-local memoization merits a separate core proposal for retained, repeatedly rebound passive compositions. Neither experiment measures the frequency of such rebinding in applications.

All 67 structural tests passed on both CI hosts. The forced cold-cache and Binder contracts also passed under free-threaded CPython 3.14 with the GIL explicitly disabled. Both strict static checks passed. The four raw CI files checked into this report match the SHA-256 digests printed by their producing jobs. [Measurements, typing and free-threaded contracts](https://github.com/measort/LensPy/actions/runs/46860870679) · [Package checks](https://github.com/measort/LensPy/actions/runs/46860870064) · [Earlier experiment matrix](https://github.com/measort/LensPy/actions/runs/46860870106)

The subsequent mutable-alias witness brought the suite to 68 structural tests. At research commit `79aa6dd091da8b05643676695deb9d552ffa60be` both CI hosts passed them, and both strict checkers accepted the 13 positive assertions and enforced ten intended diagnostic sites. The runtime binder measured in the original samples is identical. This run also compared the independent core patch with its exact main baseline and exercised its own race test with the GIL disabled. [Expanded CI](https://github.com/measort/LensPy/actions/runs/46863020547) · [Independent package CI](https://github.com/measort/LensPy/actions/runs/46863020935) · [Core comparison and raw samples](ST4-description.md#exact-core-candidate-in-ci)
