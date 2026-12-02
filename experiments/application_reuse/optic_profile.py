"""Count synchronous bindings by instance in a separate, untimed replay."""

import gc
import sys
import tracemalloc
from collections import Counter
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from unittest.mock import patch

from lenspy import Update, optics


@dataclass
class Instance:
    number: int
    kind: str
    born: str
    path_steps: int = 1
    tree_height: int = 1
    binds: Counter = field(default_factory=Counter)
    direct_update_calls: Counter = field(default_factory=Counter)
    filled_on_bind: int = 0
    hits_on_bind: int = 0

    def summary(self):
        return {
            "number": self.number,
            "kind": self.kind,
            "born": self.born,
            "path_steps": self.path_steps,
            "tree_height": self.tree_height,
            "modify_binds": sum(self.binds.values()),
            "repeat_binds": max(0, sum(self.binds.values()) - 1),
            "binds_by_phase": dict(self.binds),
            "direct_update_calls_by_phase": dict(self.direct_update_calls),
            "cache_fills": self.filled_on_bind,
            "binds_arriving_with_cached_display": self.hits_on_bind,
        }


class OpticProfile:
    """Assign creation sequence numbers without holding optics or Updates alive.

    The three workloads are serial. FastAPI may execute a handler on another
    thread while the driver awaits it, so the current phase belongs to the
    whole replay. Each constructor refreshes its address entry before reuse.
    """

    def __init__(self):
        self._phase = "setup"
        self._records = []
        self._optics = {}
        self._updates = {}
        self._patches = ExitStack()

    @contextmanager
    def phase(self, name):
        previous = self._phase
        self._phase = name
        try:
            yield
        finally:
            self._phase = previous

    def _register(self, optic):
        record = Instance(len(self._records) + 1, type(optic).__name__, self._phase)
        self._records.append(record)
        self._optics[id(optic)] = record

    def __enter__(self):
        if tracemalloc.is_tracing():
            raise RuntimeError("use a fresh process for the allocation census")
        tracemalloc.start(1)
        self._patches.callback(tracemalloc.stop)

        def watch_constructor(original):
            def initialize(optic, *args, **kwargs):
                original(optic, *args, **kwargs)
                self._register(optic)

            return initialize

        compose = optics._compose
        modify = optics._Writable.modify
        init_update = Update.__init__
        call_update = Update.__call__

        def composed(outer, inner):
            result = compose(outer, inner)
            a, b = self._optics[id(outer)], self._optics[id(inner)]
            result_record = self._optics[id(result)]
            result_record.path_steps = a.path_steps + b.path_steps
            result_record.tree_height = 1 + max(a.tree_height, b.tree_height)
            return result

        def initialized(update, *args, **kwargs):
            self._updates.pop(id(update), None)
            init_update(update, *args, **kwargs)

        def bound(optic, operation, /, **kwargs):
            record = self._optics[id(optic)]
            previous = getattr(optic, "_modify_display", None)
            update = modify(optic, operation, **kwargs)
            record.binds[self._phase] += 1
            if previous is not None:
                record.hits_on_bind += 1
            elif getattr(optic, "_modify_display", None) is not None:
                record.filled_on_bind += 1
            self._updates[id(update)] = record
            return update

        def executed(update, source, /):
            record = self._updates.get(id(update))
            if record is not None:
                record.direct_update_calls[self._phase] += 1
            return call_update(update, source)

        for cls in (optics._Writable, optics.PPrism):
            self._patches.enter_context(
                patch.object(cls, "__init__", watch_constructor(cls.__init__))
            )
        for owner, name, wrapper in (
            (optics, "_compose", composed),
            (optics._Writable, "modify", bound),
            (Update, "__init__", initialized),
            (Update, "__call__", executed),
        ):
            self._patches.enter_context(patch.object(owner, name, wrapper))
        return self

    def __exit__(self, *exc):
        return self._patches.__exit__(*exc)

    def snapshot(self, roots=None):
        """Take a post-GC live-object census; report only measured optic state.

        Named roots identify objects directly held by the application. The
        live census also includes indirectly retained optics or bound Updates.
        Object sizes and distinct cached strings are counted separately. The
        traced byte total is a different measure: live allocations originating
        in LensPy files since profiling began. These measures can overlap.
        """
        gc.collect()
        package = Path(optics.__file__).resolve().parent
        allocations = {}
        for stat in tracemalloc.take_snapshot().statistics("filename"):
            path = Path(stat.traceback[0].filename)
            if path.is_absolute() and path.parent.resolve() == package:
                allocations[path.name] = {"bytes": stat.size, "blocks": stat.count}
        live = []
        updates = Counter()
        update_bytes = 0
        text_sizes = {}
        for obj in gc.get_objects():
            key = id(obj)
            if key in self._optics and issubclass(type(obj), optics._Writable):
                record = self._optics[key]
                cached = getattr(obj, "_modify_display", None)
                if cached is not None:
                    text_sizes[id(cached)] = sys.getsizeof(cached)
                live.append(
                    {
                        "number": record.number,
                        "optic_bytes": sys.getsizeof(obj),
                        "cached_text_bytes": 0
                        if cached is None
                        else sys.getsizeof(cached),
                    }
                )
            elif type(obj) is Update and key in self._updates:
                updates[self._updates[key].number] += 1
                update_bytes += sys.getsizeof(obj)
        live.sort(key=lambda row: row["number"])
        return {
            "direct_roots": {
                name: {
                    "type": type(obj).__name__,
                    "optic_number": self._optics[id(obj)].number
                    if isinstance(obj, optics._Writable) and id(obj) in self._optics
                    else None,
                }
                for name, obj in (roots or {}).items()
            },
            "live_optics": live,
            "live_optic_bytes": sum(row["optic_bytes"] for row in live),
            "distinct_cached_text_bytes": sum(text_sizes.values()),
            "live_directly_bound_updates_by_optic": dict(sorted(updates.items())),
            "live_directly_bound_update_bytes": update_bytes,
            "live_bytes_allocated_in_lenspy_since_start": sum(
                x["bytes"] for x in allocations.values()
            ),
            "allocation_sites_in_lenspy": allocations,
        }

    def report(self):
        return {"instances": [record.summary() for record in self._records]}
