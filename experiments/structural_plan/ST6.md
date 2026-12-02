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

## Status

Performance results are pending CI. No package source, public API or main
changes are proposed in this experiment.
