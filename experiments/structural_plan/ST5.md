# ST-5 · Callback-independent Profunctor recipe binders

## Research question

ST-3 prepared a family of built-in paths by extracting private item/list recipes.
ST-5 asks whether callback-independent preparation can be derived from the existing
Profunctor recipe algebra itself, rather than from a second path interpreter.

The prototype interprets one optic recipe into a Binder:

    Binder = Callable[[FocusCallback], SourceRunner]

A prepared optic retains this Binder. Each callback binding supplies a new
focus callback and receives an ordinary LensPy Update. The Update still executes
the same fast structural walk; only recipe interpretation is moved out of the
binding path.

## Algebra

The experimental FastBinderP represents each Profunctor program as a function
from a focus callback to a source runner. Its dimap, first, right, wander, lens,
prism, affine, item and each_list operations build this callback-parameterized
program. It is intentionally a fast-backend prototype.

The optic recipe is interpreted once:

    binder = optic._recipe(FastBinderP(), identity_binder)

Binding then supplies the callback:

    run = binder(callback)
    update = Update(run, description, backend="fast")

The resulting Update is composed with the existing Update.then().

## Purity contract

Recipe interpretation is user-extensible. Caching it changes how often
recipe code executes. Therefore prepare_optic requires an explicit
assume_pure_recipe=True assertion. This is not inferred from Python callables.

The prototype is limited to recipes that are stable and side-effect-free during
interpretation. It does not claim that every custom recipe is safe to cache.
The callback itself is not cached; each binding gets an independent runner.
No source object or callback is retained by PreparedOptic.

## Semantic tests

test_st5.py compares prepared binders against ordinary fast Updates for nested
item/each_list paths, empty traversals, type-changing traversals, custom lens
and traversal recipes, prism/affine match and miss cases, callback ordering,
exceptions, re-entry/reuse and independent callbacks.

The experiment is deliberately synchronous and fast-backend-only. Async and
checked recipes are not included.

## Benchmark

benchmark_st5.py compares:
- ordinary reusable LensPy fast Updates;
- ST-5 per-optic prepared recipe binders;
- ST-3 closure and specialized families;
- the ST-3 handwritten baseline.

It separates optic construction, binder/family preparation, binding, hot
execution and complete sessions. The fixture reuses the ST-3 uv.lock wheel
catalog and synthetic sparse callback profiles so the comparisons share the
same inputs and callbacks.

## Status

The semantic prototype and CI measurements are pending. No public API or
package source changes are proposed in this experiment.
