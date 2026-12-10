"""Run summary and its canonical rendering.

The summary is the only thing most operators look at, so it stays small and
flat: exactly the eleven documented counters plus the busiest codecs as
``[codec, count]`` pairs.  It carries no wall-clock reading and no other
run-dependent value, so two builds over the same batch render to exactly the
same text, the rendered text is itself the canonical compact JSON form, and
parsing it back yields the report object unchanged.
"""

from __future__ import annotations

import json

from . import __version__


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_codec = {}
    for record in state["records"]:
        name = record["codec"]
        per_codec[name] = per_codec.get(name, 0) + 1
    busiest = sorted(per_codec.items(), key=lambda pair: (-pair[1], pair[0]))[:3]
    top_codecs = [[name, count] for name, count in busiest]

    cache_stats = state["cache"].stats()
    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))

    return {
        "clips": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "indexed": int(state["index"].get("indexed", 0)),
        "plans": int(stats.get("plans", 0)),
        "candidates": int(stats.get("candidates", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_codecs": top_codecs,
        "version": __version__,
    }


def render(report):
    """Render a report as canonical compact, key-sorted JSON text."""
    return json.dumps(
        report, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    )
