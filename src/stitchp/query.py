"""Request validation and result assembly.

A request is exactly three keys: ``profile`` (one of the canvas names in
:mod:`stitchp.index`), ``min_score`` (a plain ``int`` in ``0..SCORE_MAX``)
and ``limit`` (a plain ``int`` in ``1..LIMIT_MAX``).  Bools, floats,
strings, extra keys and missing keys are all refused; a refused request costs
no work and leaves no trace on the state.

Assembly walks the posting list of the requested canvas (which only contains
segments that feed it), re-checks the canvas fit, applies the score floor,
orders the result best first with the segment id as the tie breaker and trims
to the limit only after the floor has been applied -- exactly the order of
the independent reference reader in ``tests/test_public.py``.  Duplicate
segment rows are deliberately retained: the arrangement list counts every
entry, including repeated ids and empty result sets.

Accounting is sparse: one unit per cache miss (the request touch) plus one
unit per emitted hit.  A cached answer is handed back without any charge,
which makes a same-batch replay cheap and identical.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = index_mod.SCORE_MAX
LIMIT_MAX = 50

_FIELDS = ("profile", "min_score", "limit")
_FIELD_SET = frozenset(_FIELDS)


def _plain_int(value):
    """A real integer, excluding ``bool`` (which is an ``int`` subclass)."""
    return isinstance(value, int) and not isinstance(value, bool)


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec.keys()) != _FIELD_SET:
        return False, "bad_keys"

    name = spec["profile"]
    if not isinstance(name, str) or name not in index_mod.PROFILE_BY_NAME:
        return False, "bad_target"

    floor = spec["min_score"]
    if not _plain_int(floor) or not 0 <= floor <= SCORE_MAX:
        return False, "bad_min_score"

    limit = spec["limit"]
    if not _plain_int(limit) or not 1 <= limit <= LIMIT_MAX:
        return False, "bad_limit"

    return True, ""


def _hit(record, name, score):
    return {
        "id": record["seg"],
        "profile": name,
        "quality": int(score),
        "fps": int(record["fps"]),
    }


def _assemble(index, name, floor, limit):
    """Build the reference-exact ordered hit list for one valid request."""
    tgt = index_mod.PROFILE_BY_NAME[name]
    records = index["records"]
    rows = []
    for record_id in index["postings"][name]:
        record = records[int(record_id)]
        # The posting list is built from the same predicate; re-checking keeps
        # a deserialised or hand-built structure honest.
        if not index_mod.feeds(record, tgt):
            continue
        score = index_mod.score_of(record, tgt)
        if score < floor:
            continue
        rows.append((score, record))
    # Best score first; equal scores break by segment id lexicographically.
    # The sort is stable, so fully equal rows keep manifest/acceptance order.
    rows.sort(key=lambda pair: (-pair[0], pair[1]["seg"]))
    return [_hit(record, name, score) for score, record in rows[:limit]]


def run(index, cache, spec, meter=None):
    """Assemble the hits for one request.

    Returns the hit list, or ``None`` when the request fails validation (the
    caller turns that into an ``ok: False`` envelope without touching state).
    """
    meter = meter if meter is not None else Meter()

    ok, _reason = validate(spec)
    if not ok:
        return None

    hits = cache.get(spec)
    if hits is None:
        meter.charge(1)
        hits = _assemble(
            index, spec["profile"], spec["min_score"], spec["limit"]
        )
        meter.charge(len(hits))
        cache.put(spec, hits)
    return hits
