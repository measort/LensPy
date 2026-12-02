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
