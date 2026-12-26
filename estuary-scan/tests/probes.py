"""Independent public-API implementation for testing learner-supplied tests."""
from estuary.core import InvalidCursor, LayoutChanged, Page, Position, ScanUnstable, SnapshotExpired, decode, encode


def _events(store, lane, cut, lo, hi, after, epoch):
    # (key, cell) is a visible record. (key, None) is a coverage marker.
    while True:
        block = store.window(lane, at=cut, start=lo, stop=hi, after=after, epoch=epoch)
        for cell in block.items:
            yield cell.key, cell
        if block.through is None:
            return
        after = block.through
        yield after, None


def merged(streams, fault):
    heads = [next(st, None) for st in streams]
    while any(heads):
        key = min(row[0] for row in heads if row is not None)
        which = [i for i, item in enumerate(heads) if item and item[0] == key]
        group = [heads[i][1] for i in which if heads[i][1] is not None]
        if fault == "stale-after-delete":
            group = [c for c in group if c.value is not None]
        if group:
            last = sorted(group, key=lambda c: c.version)[-1]
            if last.value is not None:
                yield key, last.value
        for i in which:
            heads[i] = next(streams[i], None)


def read(store, fence, cut, first, end, position, fault):
    for span in fence.spans:
        low = max(first, span.start)
        high = min((s for s in (end, span.stop) if s is not None), default=None)
        if high is not None and (low >= high or position is not None and position >= high):
            continue
        anchor = None if position is None or position < low else position
        events = [_events(store, i, cut, low, high, anchor, fence.epoch) for i in span.owners]
        yield from merged(events, fault)


def variant(fault):
    class Probe:
        def __init__(self, store):
            self.store = store

        def scan_page(self, start, stop, limit, cursor=None):
            if type(start) is not str or stop is not None and type(stop) is not str:
                raise ValueError()
            if stop is not None and start > stop or type(limit) is not int or not 1 <= limit <= 64:
                raise ValueError()
            b = self.store.barrier()
            cut = b.safe
            after = None
            if cursor is not None:
                p = decode(cursor)
                if (p.space, p.start, p.stop) != (b.space, start, stop):
                    raise InvalidCursor()
                if p.version > cut or p.last < start or stop is not None and p.last >= stop:
                    raise InvalidCursor()
                if p.version < b.floor:
                    raise SnapshotExpired()
                if fault != "moving-cut":
                    cut = p.version
                after = p.last
            if stop == start and fault != "inclusive-stop":
                return Page(cut, (), None)
            upper = stop + chr(0) if fault == "inclusive-stop" and stop is not None else stop
            for attempt in range(3):
                if attempt:
                    b = self.store.barrier()
                    if fault == "retry-cut" and cursor is None:
                        cut = b.safe
                    if cut < b.floor:
                        raise SnapshotExpired()
                out = []
                try:
                    for row in read(self.store, b, cut, start, upper, after, fault):
                        out.append(row)
                        if len(out) > limit:
                            break
                except LayoutChanged:
                    if attempt == 1 and fault == "retry-count":
                        raise ScanUnstable() from None
                    if attempt == 1 and fault == "retry-partial":
                        # The same premature stop, returning the tentative prefix.
                        return Page(cut, tuple(out), None)
                    continue
                token = None
                if len(out) > limit or (len(out) == limit and fault == "extra-page"):
                    token = encode(Position(b.space, cut, start, stop, out[limit - 1][0]))
                return Page(cut, tuple(out[:limit]), token)
            raise ScanUnstable()

    return Probe
