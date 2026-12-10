"""Bounded store for assembled request answers.

The key of an entry is the whole request -- canvas profile, score floor and
limit all decide the answer -- so all three take part in the key.  When the
store is full the least recently used resident is dropped, which keeps a burst
of distinct requests from growing it without bound while a repeated request
still finds its answer.  A capacity of zero (or less) stores nothing at all.

Residents are kept as tuples of independent hit dictionaries and handed back
as fresh lists of fresh dictionaries, so a caller mutating a returned answer
can never poison the resident that the retention table and the index must
agree on.
"""

from __future__ import annotations

from collections import OrderedDict


def _copy_value(value):
    """Store-side deep-ish copy: tuple of independent hit dicts."""
    return tuple(dict(item) for item in value)


def _clone_value(value):
    """Return a fresh list of fresh hit dicts to a caller."""
    return [dict(item) for item in value]


class Cache:
    """A small key/value store with a bounded resident count."""

    def __init__(self, capacity=8):
        self.capacity = int(capacity)
        self._data = OrderedDict()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key_of(spec):
        return (
            spec.get("profile"),
            spec.get("min_score"),
            spec.get("limit"),
        )

    def get(self, spec):
        key = self.key_of(spec)
        if key in self._data:
            self.hits += 1
            self._data.move_to_end(key)
            return _clone_value(self._data[key])
        self.misses += 1
        return None

    def put(self, spec, value):
        if self.capacity <= 0:
            return
        key = self.key_of(spec)
        if key in self._data:
            self._data[key] = _copy_value(value)
            self._data.move_to_end(key)
            return
        self._data[key] = _copy_value(value)
        self._data.move_to_end(key)
        while len(self._data) > self.capacity:
            self._data.popitem(last=False)

    def stats(self):
        return {"hits": self.hits, "misses": self.misses, "size": len(self._data)}

    def keys(self):
        return list(self._data)
