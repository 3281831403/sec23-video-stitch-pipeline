"""Filing and scoring for segments.

Every accepted segment is filed under each target profile, so a request can
walk a short list for its profile instead of the whole table.  The score is a
plain estimate of how well the segment survives the target.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the profile table is
still moving.

One unit is charged per segment and profile placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

PROFILES = (
    {"name": "c720", "w": 1280, "h": 720, "budget": 60, "unit": 1000},
    {"name": "c1080", "w": 1920, "h": 1080, "budget": 60, "unit": 1200},
    {"name": "c1440", "w": 2560, "h": 1440, "budget": 60, "unit": 1500},
    {"name": "c2160", "w": 3840, "h": 2160, "budget": 120, "unit": 2000},
)

PROFILE_BY_NAME = {tgt["name"]: tgt for tgt in PROFILES}

SCORE_MAX = 1000

_MAGIC = "STP1"


def score_of(record, tgt):
    """Predicted score for one segment at one profile."""
    return round(80 + 5 * (record["fps"] / 2.0), 3)


def feeds(record, tgt):
    """True when the segment can be handled at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "levels": [dict(tgt) for tgt in PROFILES],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every segment under every profile; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tgt["name"]: [] for tgt in PROFILES}
    for record in records:
        for tgt in PROFILES:
            meter.charge(1)
            postings[tgt["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)