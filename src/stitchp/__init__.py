"""Video stitch planning pipeline

A stitching farm keeps a few canvas profiles with their own frame size and
frame rate budget.  Every recorded segment is filed against the canvases it
can be placed on, and a request picks the segments that fit one canvas best.

Stages talk to each other through plain dicts.  The shapes below are part of the
public contract and must stay stable:

    Record = {"id": int, "seg": str, "codec": str, "w": int, "h": int, "fps": int, "ms": int}
    Hit    = {"id": str, "profile": str, "quality": int, "fps": int}
    Request = {"profile": str, "min_score": int, "limit": int}
    State  = see :mod:`stitchp.pipeline`

Target profiles are ``c720``, ``c1080``, ``c1440``, ``c2160``; the profile table
lives in :mod:`stitchp.index`.

Work is accounted in abstract units.  Every stage charges a unit for each item
it touches (a manifest line, a filed segment, a posting entry, an emitted hit).
When a caller supplies a meter the stage charges that one, otherwise it charges
a throw-away meter; that keeps the accounting free of module level state and
reproducible from run to run.
"""

__all__ = ["Meter", "__version__"]

__version__ = "1"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops