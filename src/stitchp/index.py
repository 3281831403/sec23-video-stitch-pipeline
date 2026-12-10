"""Canvas profiles, filing, exact scoring and compact serialisation.

The farm keeps four canvas profiles.  Each accepted segment is filed under the
profiles it can actually be placed on -- its width/height must cover the canvas
and its frame rate must not exceed the canvas budget -- so a request walks a
short posting list instead of the whole table.

The score is the integer contract estimate used by the independent reference
reader::

    score = clamp(200 + 6 * ((min(fps, budget) * 1000) // unit), 0, 1000)

Serialisation is a compact, deterministic payload: a fixed magic prefix followed
by zlib-compressed canonical JSON holding the packed record rows and the
posting lists.  There is no wall-clock reading, randomness or host-specific
value, so feeding the same records in the same order always produces the same
bytes and a payload written out after a read comes back byte-identical.

Cost is one unit per accepted record; filing a record under every canvas it
serves is part of accepting it, not a separately measured step.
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

# Fixed field order for the packed record rows; ``id`` is the row position and
# equals the index used by the posting lists.
_RECORD_FIELDS = ("id", "seg", "codec", "w", "h", "fps", "ms")


def score_of(record, tgt):
    """Predicted contract score for one segment at one canvas profile."""
    effective_fps = min(int(record["fps"]), int(tgt["budget"]))
    score = 200 + 6 * ((effective_fps * 1000) // int(tgt["unit"]))
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return score


def feeds(record, tgt):
    """True when the segment can be placed on the canvas at all.

    The canvas must not be larger than the segment in either dimension and the
    segment frame rate must stay within the canvas frame-rate budget.  Codec and
    duration are intake validity only; they do not gate canvas placement.
    """
    return (
        int(record["w"]) >= int(tgt["w"])
        and int(record["h"]) >= int(tgt["h"])
        and int(record["fps"]) <= int(tgt["budget"])
    )


def _structure(records, postings, indexed):
    return {
        "records": list(records),
        "levels": [dict(tgt) for tgt in PROFILES],
        "postings": postings,
        "indexed": indexed,
    }


def build(records, meter=None):
    """File every accepted segment under the canvases it can serve."""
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
    """One compact list per record, field order fixed by ``_RECORD_FIELDS``."""
    return [[record[field] for field in _RECORD_FIELDS] for record in records]


def _unpacked_records(rows):
    records = []
    for position, row in enumerate(rows):
        record = dict(zip(_RECORD_FIELDS, row))
        # The row position is the canonical id used by the postings.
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
    return _MAGIC_BYTES + zlib.compress(raw, 9)


def serialize(index):
    """Write the index out as deterministic compact bytes."""
    return _encode_payload(index)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    data = bytes(data)
    if not data.startswith(_MAGIC_BYTES):
        raise ValueError("unknown index payload")
    raw = zlib.decompress(data[len(_MAGIC_BYTES):])
    payload = json.loads(raw.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    records = _unpacked_records(payload.get("records", ()))
    postings = {
        name: list(payload.get("postings", {}).get(name, ()))
        for name in PROFILE_NAMES
    }
    indexed = sum(len(ids) for ids in postings.values())
    return _structure(records, postings, indexed)
