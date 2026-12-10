"""Intake for raw segment manifest lines.

A manifest line has exactly six ``|`` separated fields::

    seg|codec|w|h|fps|ms

Every line is validated against the same contract the independent reference
reader (``tests/test_public.py`` / ``tools/bench.py``) uses as ground truth:

* exactly six fields (an empty line, a missing or extra field is refused);
* ``seg`` matches ``[a-z][a-z0-9_-]{1,15}`` (lower-case start, 2..16 chars);
* ``codec`` normalises (strip + lower-case) to one of ``h264``, ``hevc``,
  ``av1``, ``prores`` (upper-case spellings are accepted);
* ``w``/``h``/``fps``/``ms`` are plain decimal digit runs of at most seven
  digits (no signs, decimals or letters);
* width/height are even and inside ``[128, 7680]`` / ``[128, 4320]``;
* fps is one of the canvas frame-rate set ``24, 25, 30, 50, 60, 120``;
* duration ``ms`` lies in ``[1000, 3600000]``.

Refused lines are counted under a stable reason code so the summary accounts
for every handed-over line exactly once and the books never move for junk.

Metering is sparse and deterministic: one unit per raw line touched.  Filing an
accepted record into the canvas index is charged by :mod:`stitchp.index` as one
unit per accepted record, so no line is billed twice.
"""

from __future__ import annotations

import re

from . import Meter

CODECS = ("h264", "hevc", "av1", "prores")
CODEC_SET = frozenset(CODECS)

#: Segment id grammar shared with the independent oracle.
KEY_RE = re.compile(r"[a-z][a-z0-9_-]{1,15}\Z")
#: Plain decimal integers, at most seven digits (no sign, no leading issue
#: beyond the grammar itself; ``0001`` is still a digit run).
DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

W_MIN, W_MAX = 128, 7680
H_MIN, H_MAX = 128, 4320
FPS_SET = frozenset((24, 25, 30, 50, 60, 120))
MS_MIN, MS_MAX = 1000, 3600000

# Stable rejection codes, one per failure class (priority order mirrors the
# independent reference reader's checks).
REASON_FIELDS = "bad_fields"
REASON_KEY = "bad_key"
REASON_CODEC = "bad_codec"
REASON_DIMENSIONS = "bad_dimensions"
REASON_FPS = "bad_fps"
REASON_DURATION = "bad_duration"


def clean_codec(codec):
    """Normalise a codec spelling for storage/display: strip and lower-case."""
    return codec.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def check_line(line):
    """Validate one raw manifest line.

    Returns ``(record, "")`` for an accepted line (the record has no ``id``
    yet; the caller assigns the dense acceptance id) or ``(None, reason)``
    for a refused line.  Never raises on malformed input.
    """
    if not isinstance(line, str):
        return None, REASON_FIELDS

    parts = line.strip().split("|")
    if len(parts) != 6:
        return None, REASON_FIELDS

    seg, codec_text, w_text, h_text, fps_text, ms_text = parts

    if not KEY_RE.match(seg):
        return None, REASON_KEY

    codec = clean_codec(codec_text)
    if codec not in CODEC_SET:
        return None, REASON_CODEC

    if not DIGITS_RE.match(w_text) or not DIGITS_RE.match(h_text):
        return None, REASON_DIMENSIONS
    w, h = int(w_text), int(h_text)
    if (
        w % 2
        or h % 2
        or not (W_MIN <= w <= W_MAX)
        or not (H_MIN <= h <= H_MAX)
    ):
        return None, REASON_DIMENSIONS

    if not DIGITS_RE.match(fps_text):
        return None, REASON_FPS
    fps = int(fps_text)
    if fps not in FPS_SET:
        return None, REASON_FPS

    if not DIGITS_RE.match(ms_text):
        return None, REASON_DURATION
    ms = int(ms_text)
    if not (MS_MIN <= ms <= MS_MAX):
        return None, REASON_DURATION

    return (
        {
            "seg": seg,
            "codec": codec,
            "w": w,
            "h": h,
            "fps": fps,
            "ms": ms,
        },
        "",
    )


def parse_lines(lines, meter=None):
    """Split and validate raw manifest lines.

    Returns ``(records, reasons)``.  ``reasons`` maps a stable code to the
    number of lines dropped for it; accepted records get dense ids starting
    at 0 in acceptance order.  One meter unit is charged per raw line.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        payload, code = check_line(line)
        if payload is None:
            _bump(reasons, code)
            continue
        payload["id"] = len(records)
        records.append(payload)
    return records, reasons
