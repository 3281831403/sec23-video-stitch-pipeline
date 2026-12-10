"""Canvas profiles, filing, contract scoring and compact serialisation.

A stitching farm keeps four canvas profiles, each with its own frame size and
frame-rate budget.  Every accepted segment is filed under the profiles it can
actually be placed on -- its width and height must cover the canvas and its
frame rate must not exceed the canvas budget -- so a request walks a short
posting list for its canvas instead of the whole table.

The score is the integer contract estimate used by the independent reference
reader shipped in ``tests/test_public.py``::

    score = clamp(200 + 6 * ((min(fps, budget) * 1000) // unit), 0, 1000)

Serialisation is a compact, deterministic payload: a fixed ``STP2`` prefix
followed by zlib-compressed canonical JSON holding position-packed record
rows and the posting lists.  There is no wall-clock reading, randomness or
host-specific value, so feeding the same records in the same order always
produces the same bytes and a payload written out after a read comes back
byte-identical.

Work accounting is deliberately sparse: :func:`build` charges one unit per
accepted record (filing it under every canvas it serves is part of accepting
it), not one unit per profile placement.
"""

from __future__ import annotations

import json
import zlib

from . import Meter

PROFILES = (
    {"name": "c720", "w": 1280, "h": 720, "budget": 60, "unit": 1000},
    {"name": "c1080", "w": 1920, "h": 1080, "budget": 60, "unit": 1200},
    {"name": "c1440", "w": 2560, "h": 1440, "budget": 60, "unit": 1500},
    {"name": "c2160", "w": 3840, "h": 2160, "budget": 120, "unit": 2000},
)

PROFILE_BY_NAME = {tgt["name"]: tgt for tgt in PROFILES}
PROFILE_NAMES = tuple(tgt["name"] for tgt in PROFILES)

SCORE_MAX = 1000

_MAGIC = "STP2"
_MAGIC_BYTES = _MAGIC.encode("ascii")

# Fixed field order for the packed record rows; the row position equals the
# dense record id used by the posting lists.
_RECORD_FIELDS = ("id", "seg", "codec", "w", "h", "fps", "ms")


def score_of(record, tgt):
    """Predicted contract score for one segment at one canvas profile.

    Returns a plain ``int`` in ``[0, SCORE_MAX]``, exactly matching the
    reference scoring formula.
    """
    effective_fps = min(int(record["fps"]), int(tgt["budget"]))
    score = 200 + 6 * ((effective_fps * 1000) // int(tgt["unit"]))
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def feeds(record, tgt):
    """True when the segment can be placed on the canvas without letterboxing.

    The segment must be at least as wide and at least as tall as the canvas
    (so it can cover the frame with a downscale plus crop, never leaving the
    black bars the canvas margin guard exists to reject) and its frame rate
    must stay within the canvas budget.  Codec and duration are intake
    validity only; they do not gate canvas placement.
    """
    return (
        int(record["w"]) >= int(tgt["w"])
        and int(record["h"]) >= int(tgt["h"])
        and int(record["fps"]) <= int(tgt["budget"])
    )


def _structure(records, postings, indexed=None):
    if indexed is None:
        indexed = sum(len(ids) for ids in postings.values())
    return {
        "records": list(records),
        "levels": [dict(tgt) for tgt in PROFILES],
        "postings": postings,
        "indexed": int(indexed),
    }


def build(records, meter=None):
    """File every accepted segment under the canvases it can serve.

    One meter unit is charged per accepted record; posting lists only contain
    the ids of records that pass :func:`feeds`.
    """
    meter = meter if meter is not None else Meter()
    postings = {name: [] for name in PROFILE_NAMES}
    indexed = 0
    for record in records:
        meter.charge(1)
        record_id = int(record["id"])
        for tgt in PROFILES:
            if feeds(record, tgt):
                postings[tgt["name"]].append(record_id)
                indexed += 1
    return _structure(records, postings, indexed)


def _packed_records(records):
    """One compact positional row per record, field order fixed."""
    return [[record[field] for field in _RECORD_FIELDS] for record in records]


def _unpacked_records(rows):
    records = []
    for position, row in enumerate(rows):
        record = dict(zip(_RECORD_FIELDS, row))
        # The row position is the canonical dense id used by the postings.
        record["id"] = position
        records.append(record)
    return records


def _encode_payload(index):
    payload = {
        "magic": _MAGIC,
        "records": _packed_records(index["records"]),
        "postings": {
            name: list(index["postings"].get(name, ())) for name in PROFILE_NAMES
        },
    }
    raw = json.dumps(
        payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    # zlib's stream header carries no timestamp, so compression is deterministic.
    return _MAGIC_BYTES + zlib.compress(raw, 9)


def serialize(index):
    """Write the index out as deterministic compact bytes."""
    return _encode_payload(index)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output.

    Accepts ``bytes``/``bytearray`` (and plain ``str`` for convenience).
    Re-serialising the restored structure yields the original bytes.
    """
    if isinstance(data, str):
        data = data.encode("utf-8")
    data = bytes(data)
    if not data.startswith(_MAGIC_BYTES):
        raise ValueError("unknown index payload")
    raw = zlib.decompress(data[len(_MAGIC_BYTES):])
    payload = json.loads(raw.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = _unpacked_records(payload.get("records", ()))
    postings = {
        name: [int(record_id) for record_id in payload.get("postings", {}).get(name, ())]
        for name in PROFILE_NAMES
    }
    return _structure(records, postings)
