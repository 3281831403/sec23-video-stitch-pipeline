"""End to end wiring.

``build`` turns a batch of manifest lines into the state every later call
works against; ``plan`` answers one target request; ``summarize`` and ``text``
expose the run summary.

The whole batch is handed to intake in one call so each line is charged once
on the caller's meter and the build cost is exactly intake lines plus
accepted records filed into the canvas index.  Plan work is accounted on the
state's own meter, which starts at zero for every build and is independent of
the meter (if any) the caller supplied for intake.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of manifest lines."""
    meter = meter if meter is not None else Meter()

    records, reasons = ingest_mod.parse_lines(lines, meter=meter)
    index_obj = index_mod.build(records, meter=meter)

    return {
        "capacity": int(capacity),
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "rejected": sum(reasons.values()),
            "reject_reasons": reasons,
            "plans": 0,
            "candidates": 0,
        },
    }


def plan(state, spec):
    """Answer one request; ``{"ok": bool, "hits": [...]}``.

    A request that fails validation is answered with ``ok`` false and no
    hits, and leaves the state exactly as it was: no plan counter, no
    candidate counter, no cache or plan-meter movement and no index change.
    """
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    if hits is None:
        return {"ok": False, "hits": []}

    state["stats"]["plans"] += 1
    state["stats"]["candidates"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
