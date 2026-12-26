"""Lifetime and allocation-growth probes for a scan that must reach EOF."""
import gc
import tracemalloc
from weakref import WeakValueDictionary

from estuary.core import Cell, Page, Position, Span, Store, Window, encode


def make_rows(count):
    return tuple(tuple(Cell(f"{i:05d}", 3, None) for i in range(lane, count, 3)) for lane in range(3))


class LifetimeStore(Store):
    """Provide fresh records, so the index itself keeps none of the probed objects alive."""

    def __init__(self, count):
        super().__init__("leases", 1, 3, (3, 3, 3), make_rows(count), width=3)
        self._live = WeakValueDictionary()
        self._peak = 0
        self._sequence = 0

    def _remember(self, item):
        self._sequence += 1
        self._live[self._sequence] = item
        self._peak = max(self._peak, len(self._live))
        return item

    def window(self, shard, *, at, start, stop, after, epoch=None):
        block = super().window(shard, at=at, start=start, stop=stop, after=after, epoch=epoch)
        items = tuple(self._remember(Cell(c.key, c.version, c.value)) for c in block.items)
        return self._remember(Window(items, block.through))


class CountingSink:
    """The allocation probe must not count the service's normal append-only log."""

    def __init__(self):
        self.visited = self.calls = 0

    def append(self, event):
        self.calls += 1
        self.visited += event.examined


def allocated(pager, count):
    db = Store("footprint", 1, 3, (3, 3, 3), make_rows(count), width=8)
    meter = CountingSink()
    db._log = meter
    gc.collect()
    tracemalloc.start(1)
    try:
        page = pager(db).scan_page("", None, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    correct = (page.version, page.rows, page.cursor) == (3, (), None)
    complete = not db.point_reads and meter.visited == count and meter.calls == count // 8
    return peak, correct and complete


def routes(pager, count):
    # More spans, identical first page and identical IO. Build the service's
    # immutable routing table *before* measuring allocations by the client.
    cuts = ["", *(f"m{i:05d}" for i in range(count - 1)), None]
    spans = tuple(Span(lo, hi, (i % 3,)) for i, (lo, hi) in enumerate(zip(cuts, cuts[1:])))
    history = ((Cell("a", 1, "A"), Cell("b", 1, "B")), (), ())
    db = Store("routes", 1, 3, (3, 3, 3), history, width=2, spans=spans)
    gc.collect()
    tracemalloc.start(1)
    try:
        page = pager(db).scan_page("", None, 1)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    expected = Page(3, (("a", "A"),), encode(Position("routes", 3, "", None, "a")))
    ok = page == expected and not db.point_reads and len(db.reads) == 1 and db.reads[0].examined == 2
    return peak, ok


def lifetime(pager):
    peaks = []
    for count in (90, 1440):
        store = LifetimeStore(count)
        page = pager(store).scan_page("", None, 1)
        if (page.version, page.rows, page.cursor) != (3, (), None):
            return {"ok": False, "reason": "wrong-terminal-page"}
        if store.point_reads or sum(r.examined for r in store.reads) != count or len(store.reads) != count // 3:
            return {"ok": False, "reason": "work"}
        peaks.append(store._peak)
    # Use growth, never elapsed time or a machine-dependent RSS reading.
    retained = peaks[1] > 64 and peaks[1] > 2 * peaks[0]
    small, a = allocated(pager, 3072)
    large, b = allocated(pager, 49152)
    growing = large > 2 * small and large - small > 256 * 1024
    few, c = routes(pager, 128)
    many, d = routes(pager, 65536)
    copies = many > 2 * few and many - few > 256 * 1024
    return {"ok": a and b and c and d and not (retained or growing or copies),
            "route_growth": copies, "route_inputs": [128, 65536], "route_pages_ok": c and d,
            "peak_refs": peaks, "keys": [90, 1440],
            "object_growth": retained, "allocation_growth": growing, "allocation_inputs": [3072, 49152],
            "allocation_pages_ok": a and b}
