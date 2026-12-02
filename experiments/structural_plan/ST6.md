# ST-6 · Backend-parametric prepared recipe binders

## Research question

ST-5 showed that a Profunctor recipe can be interpreted once into a
callback-independent Binder. Its prototype duplicated FastP semantics in a
separate algebra and supported only the fast backend.

ST-6 asks whether the Binder algebra can instead delegate each primitive to
the existing backend interpreter. This should allow the same preparation
abstraction to preserve both FastP and FunctionP behavior.

## Design

The experimental BinderP wraps an ordinary function Profunctor:

- FastP for backend="fast";
- FunctionP for backend="reference".

Each BinderP method transforms a callback-independent Binder by delegating
the resulting operation to the selected interpreter. For example, dimap
turns the body Binder into a Binder that, when given a callback, asks the
delegate to build the ordinary source runner.

This avoids reimplementing item copying, list traversal, prism misses,
affine misses, and backend-specific identity behavior. The delegate remains
responsible for those semantics.

PreparedOptic stores the backend-specific Binder and returns an ordinary
Update tagged with the same backend. Update.then() remains the composition
mechanism.

## Purity contract

As in ST-5, recipe interpretation is cached and therefore requires an explicit
assume_pure_recipe=True assertion. This is necessary because custom recipe
constructors are user-extensible and may have observable preparation effects.

The prototype is synchronous. It does not cover AsyncUpdate, CheckedUpdate,
async checked programs, or arbitrary effectful recipe construction.

## Differential tests

test_st6.py compares both prepared backends with their corresponding ordinary
LensPy Updates for nested item/each_list paths, empty and type-changing
traversals, prism and affine matches/misses, custom lens recipes, callback
ordering, exceptions and independent reuse.

## Benchmark

benchmark_st6.py uses the ST-3 lockfile catalog and the same sparse callback
profiles. It compares ordinary fast/reference Updates, the ST-5 fast-only
Binder, and ST-6 prepared fast/reference binders. It separates optic
construction, Binder preparation, callback binding, hot execution and
complete sessions.

The workflow runs the semantic tests and benchmark on Linux and Windows.

## Results

The benchmark ran on Linux CPython 3.12.16 (Ubuntu x86-64) and Windows
CPython 3.12.10 (Windows Server 2025 AMD64), with the same lockfile fixture.

### Binder preparation and callback binding

Times are median microseconds for the three retained optics.

| Host | ST-5 fast prepare | ST-6 fast prepare | ST-6 reference prepare |
|---|---:|---:|---:|
| Linux | 5.32 | 6.92 | 6.52 |
| Windows | 6.38 | 7.64 | 7.42 |

| Host | LensPy fast bind | ST-5 fast bind | ST-6 fast bind | LensPy reference bind | ST-6 reference bind |
|---|---:|---:|---:|---:|---:|
| Linux | 21.08 | 16.64 | 16.85 | 26.52 | 22.38 |
| Windows | 24.17 | 19.34 | 19.79 | 32.53 | 26.62 |

Delegating to the existing backend adds a small preparation cost over the
fast-only ST-5 algebra. The difference is about 1.6 µs on Linux and 1.3 µs on
Windows for three optics. Binding remains faster than ordinary LensPy for
both backends; the prepared reference binder reduces reference binding by
about 16% on Linux and 18% on Windows.

### Hot execution on the 298-wheel catalog

| Host | LensPy fast | ST-5 fast | ST-6 fast | LensPy reference | ST-6 reference |
|---|---:|---:|---:|---:|---:|
| Linux | 192.83 | 195.61 | 192.83 | 450.26 | 444.49 |
| Windows | 278.40 | 279.67 | 276.00 | 634.10 | 635.69 |

The prepared runners preserve backend-specific hot behavior: ST-6 fast is
essentially identical to ordinary FastP, while ST-6 reference is essentially
identical to FunctionP. The reference backend is substantially slower than
the fast backend in this workload, as expected from their different
interpretations; ST-6 does not attempt to make them share one execution path.

### Complete sessions

Median time per execution, including preparation and binding:

| Host | Fixture | Profiles × uses | LensPy fast | ST-5 fast | ST-6 fast |
|---|---|---:|---:|---:|---:|
| Linux | One wheel | 1 × 1 | 82.18 | 81.57 | 83.92 |
| Linux | One wheel | 4 × 1 | 38.30 | 34.77 | 37.44 |
| Linux | One wheel | 1 × 8 | 13.10 | 13.44 | 13.86 |
| Linux | One wheel | 4 × 8 | 7.19 | 6.76 | 6.95 |
| Linux | 298 wheels | 1 × 1 | 291.20 | 298.41 | 291.67 |
| Linux | 298 wheels | 4 × 1 | 233.52 | 230.73 | 229.66 |
| Linux | 298 wheels | 1 × 8 | 204.17 | 204.67 | 203.39 |
| Linux | 298 wheels | 4 × 8 | 194.21 | 195.01 | 193.53 |
| Windows | One wheel | 1 × 1 | 102.50 | 104.70 | 104.37 |
| Windows | One wheel | 4 × 1 | 47.70 | 42.05 | 43.70 |
| Windows | One wheel | 1 × 8 | 15.94 | 15.43 | 16.32 |
| Windows | One wheel | 4 × 8 | 9.15 | 8.85 | 8.62 |
| Windows | 298 wheels | 1 × 1 | 395.65 | 386.33 | 400.48 |
| Windows | 298 wheels | 4 × 1 | 326.27 | 318.41 | 324.85 |
| Windows | 298 wheels | 1 × 8 | 291.68 | 289.65 | 290.59 |
| Windows | 298 wheels | 4 × 8 | 279.08 | 278.92 | 280.50 |

Complete-session results are close and vary by workload. ST-6's backend
generality does not produce a consistent end-to-end speedup over ST-5 or
ordinary LensPy. Its clearest result is that the same preparation abstraction
can preserve both fast and reference execution semantics while reducing
callback binding cost.

Raw reports are in [Linux results](results-st6-ci.json) and
[Windows results](results-st6-windows.json). The Linux and Windows experiment
run is [46855383466](https://github.com/measort/LensPy/actions/runs/46855383466).

## Interpretation and research decision

ST-6 demonstrates that the Binder algebra can delegate to FastP and FunctionP
without duplicating their structural semantics. The same recipe can therefore
produce a callback-independent prepared binder for either backend.

The generality has a small preparation/binding overhead compared with the
fast-only ST-5 prototype, but preserves backend behavior and supports
reference binding reuse. Hot execution remains at parity with the selected
ordinary backend. The benchmark does not justify replacing either execution
engine or adding a public PreparedOptic API.

This is a useful architectural result: preparation can be backend-parametric
while execution remains backend-specific. The next question is whether this
abstraction can be applied to async and checked interpreters without erasing
their sequencing, short-circuiting and validation semantics.

## Validation

All structural experiment tests passed on Linux, including the ST-6
differential tests. The Windows ST-6 differential tests and benchmark passed.
The complete package matrix passed typing, distribution, Python 3.12–3.15
core/minimum/current configurations and the pinned FastAPI application:
[package workflow](https://github.com/measort/LensPy/actions/runs/46855383457).
The experiment and Windows workflow passed:
[46855383466](https://github.com/measort/LensPy/actions/runs/46855383466).

## Status

ST-6 remains a research-only prototype. No package source, public API or main
changes are proposed. AsyncUpdate and CheckedUpdate remain unimplemented in
the Binder algebra.
