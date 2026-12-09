"""Public checks for the Video stitch planning pipeline.

The batch below is generated deterministically so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
score floor narrows a result, that the payload round-trips and that the summary
carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re

from stitchp import cache, index, pipeline, query

CODECS = ('h264', 'hevc', 'av1', 'prores')
POOLS = (
    (1280, 1920, 2560, 3840, 7680),
    (720, 1080, 1440, 2160, 4320),
    (24, 25, 30, 50, 60, 120),
    (4000, 15000, 30000, 60000, 120000, 600000)
)
W_MIN, W_MAX = 128, 7680
H_MIN, H_MAX = 128, 4320
FPS_SET = (24, 25, 30, 50, 60, 120)
MS_MIN, MS_MAX = 1000, 3600000
LEVELS = index.PROFILES
LEVEL_BY_NAME = index.PROFILE_BY_NAME

_KEY = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def make_lines(seed, n):
    """Deterministic batch of well formed manifest lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        key = "c%04d" % (position + 1)
        codec = rng.choice(CODECS)
        if rng.random() < 0.15:
            codec = codec.upper()
        values = [rng.choice(pool) for pool in POOLS]
        lines.append("|".join([key, codec] + [str(value) for value in values]))
    return lines


def bad_lines():
    """Twenty malformed manifest lines, covering every rejection reason."""
    return ["not-a-stitch-line", "g0001|h264|1920|1080|30", "g0001|h264|1920|1080|30|60000|extra", "", "G0001|h264|1920|1080|30|60000", "0001|h264|1920|1080|30|60000", "g|h264|1920|1080|30|60000", "g0001|mjpeg|1920|1080|30|60000", "g0001||1920|1080|30|60000", "g0001|h264x|1920|1080|30|60000", "g0001|h264|1921|1080|30|60000", "g0001|h264|1920|1080|37|60000", "g0001|h264|1920|1080|thirty|60000", "g0001|h264|1920|1081|30|60000", "g0001|h264|0|1080|30|60000", "g0001|h264|1920|1080|0|60000", "g0001|h264|1920|1080|30|999", "g0001|h264|1920|1080|30|3600001", "g0001|h264|99999|1080|30|60000", "g0001|h264|1920|1080|30|1m"]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    records = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        seg, codec, w_text, h_text, fps_text, ms_text = parts
        if not _KEY.match(seg):
            continue
        codec = codec.lower()
        if codec not in CODECS:
            continue
        if not _DIGITS.match(w_text) or not _DIGITS.match(h_text):
            continue
        w, h = int(w_text), int(h_text)
        if w % 2 or h % 2:
            continue
        if not (W_MIN <= w <= W_MAX and H_MIN <= h <= H_MAX):
            continue
        if not _DIGITS.match(fps_text) or int(fps_text) not in FPS_SET:
            continue
        fps = int(fps_text)
        if not _DIGITS.match(ms_text):
            continue
        ms = int(ms_text)
        if not MS_MIN <= ms <= MS_MAX:
            continue
        records.append(
            {
                "id": len(records),
                "seg": seg,
                "codec": codec,
                "seg": seg,
                "codec": codec,
                "w": w,
                "h": h,
                "fps": fps,
                "ms": ms,
            }
        )
    return records


def reference_score(record, target):
    score = 200 + 6 * ((min(record["fps"], target["budget"]) * 1000) // target["unit"])
    return min(1000, max(0, score))


def reference_feeds(record, target):
    return record["w"] >= target["w"] and record["h"] >= target["h"] and record["fps"] <= target["budget"]


def reference_hits(records, spec):
    target = LEVEL_BY_NAME[spec["profile"]]
    rows = []
    for record in records:
        if not reference_feeds(record, target):
            continue
        score = reference_score(record, target)
        if score < spec["min_score"]:
            continue
        rows.append((score, record))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["seg"]))
    return [
        {
            "id": record["seg"],
            "profile": target["name"],
            "quality": score,
            "fps": record["fps"],
        }
        for score, record in rows[: spec["limit"]]
    ]


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["clips"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_request_shape_and_order():
    lines = make_lines(12, 60)
    state = pipeline.build(lines)
    spec = {"profile": "c720", "min_score": 300, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and 0 < len(hits) <= spec["limit"]
    for hit in hits:
        assert set(hit) == {"id", "profile", "quality", "fps"}
        assert isinstance(hit["id"], str)
        assert hit["profile"] == spec["profile"]
        assert isinstance(hit["quality"], int) and not isinstance(hit["quality"], bool)
        assert isinstance(hit["fps"], int) and not isinstance(hit["fps"], bool)
    order = [(-hit["quality"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_score_floor_narrows_result():
    lines = make_lines(13, 80)
    records = parse_reference(lines)
    state = pipeline.build(lines)
    for spec in ([
        {"profile": "c720", "min_score": 400, "limit": 4},
        {"profile": "c1080", "min_score": 350, "limit": 3},
        {"profile": "c1440", "min_score": 300, "limit": 6},
    ]):
        got = [hit["id"] for hit in pipeline.plan(state, spec)["hits"]]
        want = [hit["id"] for hit in reference_hits(records, spec)]
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    records = parse_reference(lines)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for spec in ([
        {"profile": "c720", "min_score": 300, "limit": 4},
        {"profile": "c1440", "min_score": 350, "limit": 3},
        {"profile": "c2160", "min_score": 250, "limit": 6},
    ]):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert [hit["id"] for hit in from_copy] == [
            hit["id"] for hit in reference_hits(records, spec)
        ], spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    state = pipeline.build(lines)
    assert pipeline.plan(state, {"profile": "c1080", "min_score": 300, "limit": 3})["ok"] is True
    report = pipeline.summarize(state)
    expected = {
        "clips",
        "rejected",
        "reject_reasons",
        "total",
        "indexed",
        "plans",
        "candidates",
        "cache_hits",
        "cache_misses",
        "top_codecs",
        "version",
    }
    assert set(report) == expected
    assert report["version"] == "1"
    assert report["plans"] == 1
    assert report["clips"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_codecs"]
    for entry in parsed["top_codecs"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)