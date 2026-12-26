"""Read one logical page while holding only a bounded physical window per shard."""
from collections.abc import Iterator

from .core import (
    Fence,
    InvalidCursor,
    LayoutChanged,
    Page,
    Position,
    ScanUnstable,
    SnapshotExpired,
    Store,
    decode,
    encode,
)


def _position(
    fence: Fence, start: str, stop: str | None, limit: int, cursor: str | None
) -> tuple[int, str | None]:
    """Resolve the read cut. Never fall forward on a bad continuation."""
    if type(start) is not str or (stop is not None and type(stop) is not str):
        raise ValueError("string bounds required")
    if (stop is not None and start > stop) or type(limit) is not int or not 1 <= limit <= 64:
        raise ValueError("invalid interval or page size")
    if cursor is None:
        return fence.safe, None
    saved = decode(cursor)
    if (saved.space, saved.start, saved.stop) != (fence.space, start, stop):
        raise InvalidCursor("different scan")
    if saved.last < start or (stop is not None and saved.last >= stop) or saved.version > fence.safe:
        raise InvalidCursor("outside the readable range")
    if saved.version < fence.floor:
        raise SnapshotExpired("retention overtook the export")
    return saved.version, saved.last


def _live(
    store: Store, at: int, start: str, stop: str | None, after: str | None,
    epoch: int, owners: tuple[int, ...],
) -> Iterator[tuple[str, str]]:
    """Merge only keys covered by every shard, including filtered-out windows."""
    blocks = {
        s: store.window(s, at=at, start=start, stop=stop, after=after, epoch=epoch) for s in owners
    }
    index = dict.fromkeys(owners, 0)
    while True:
        # Beyond this key, an unseen version might still win. A fully read
        # shard contributes no bound. Empty future-only blocks contribute one.
        boundary = min((b.through for b in blocks.values() if b.through is not None), default=None)
        while True:
            heads = {s: b.items[index[s]] for s, b in blocks.items() if index[s] < len(b.items)}
            if not heads:
                break
            key = min(c.key for c in heads.values())
            if boundary is not None and key > boundary:
                break
            group = [s for s in heads if heads[s].key == key]
            winner = max((heads[s] for s in group), key=lambda c: c.version)
            for s in group:
                index[s] += 1
            if winner.value is not None:
                yield key, winner.value

        if boundary is None:
            return
        for s in owners:
            if blocks[s].through == boundary:
                blocks[s] = store.window(s, at=at, start=start, stop=stop, after=boundary, epoch=epoch)
                index[s] = 0


def _attempt(
    store: Store, fence: Fence, cut: int, start: str, stop: str | None, limit: int, after: str | None,
) -> Page:
    """Rows and physical progress belong only to this attempt."""
    if start == stop:
        return Page(cut, (), None)
    rows: list[tuple[str, str]] = []
    for span in fence.spans:
        lo = max(start, span.start)
        hi = stop
        if span.stop is not None and (hi is None or span.stop < hi):
            hi = span.stop
        if hi is not None and (lo >= hi or (after is not None and hi <= after)):
            continue
        anchor = after if after is not None and after >= lo else None
        for row in _live(store, cut, lo, hi, anchor, fence.epoch, span.owners):
            if len(rows) == limit:
                pos = Position(fence.space, cut, start, stop, rows[-1][0])
                return Page(cut, tuple(rows), encode(pos))
            rows.append(row)
    return Page(cut, tuple(rows), None)


class Pager:
    """A stateless export adapter. A continuation needs no original worker."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def scan_page(
        self, start: str, stop: str | None, limit: int, cursor: str | None = None
    ) -> Page:
        """Return at most limit pairs and a continuation iff one more pair exists."""
        fence = self.store.barrier()
        cut, after = _position(fence, start, stop, limit, cursor)
        changes = 0
        while True:
            try:
                return _attempt(self.store, fence, cut, start, stop, limit, after)
            except LayoutChanged:
                changes += 1
                if changes == 3:
                    raise ScanUnstable("page could not stabilize") from None
                fence = self.store.barrier()
                if cut < fence.floor:
                    raise SnapshotExpired("retention advanced during rerouting") from None
