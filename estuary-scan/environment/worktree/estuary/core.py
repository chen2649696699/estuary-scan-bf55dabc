"""Read-side simulator. Physical histories and meters belong to the service."""
from __future__ import annotations

import base64
import bisect
import json
from dataclasses import astuple, dataclass

SHARDS = (0, 1, 2)


class InvalidCursor(ValueError):
    """An unreadable position or one that does not match this query."""


class SnapshotExpired(RuntimeError):
    """The read version is older than the service's retention floor."""


@dataclass(frozen=True)
class Cell:
    key: str
    version: int
    value: str | None  # None is a tombstone. The empty string is a value.


class LayoutChanged(RuntimeError):
    """The page's read plan is obsolete. This call produced no rows."""


class ScanUnstable(RuntimeError):
    """Three consecutive attempts encountered a change of read plan."""


@dataclass(frozen=True)
class Span:
    start: str
    stop: str | None
    owners: tuple[int, ...]


WHOLE = (Span("", None, SHARDS),)


@dataclass(frozen=True)
class Layout:
    floor: int
    committed: int
    applied: tuple[int, int, int]
    history: tuple[tuple[Cell, ...], ...]
    width: int = 4
    spans: tuple[Span, ...] = WHOLE


@dataclass(frozen=True)
class Move:
    after_reads: int
    layout: Layout


@dataclass(frozen=True)
class Fence:
    space: str
    floor: int
    safe: int
    epoch: int = 0
    spans: tuple[Span, ...] = WHOLE


@dataclass(frozen=True)
class Window:
    items: tuple[Cell, ...]
    through: str | None  # exclusive resume key for the next physical window


@dataclass(frozen=True)
class Page:
    version: int
    rows: tuple[tuple[str, str], ...]
    cursor: str | None


@dataclass(frozen=True)
class Position:
    space: str
    version: int
    start: str
    stop: str | None
    last: str


@dataclass(frozen=True)
class Read:
    shard: int
    version: int
    start: str
    stop: str | None
    after: str | None
    examined: int
    epoch: int | None = None
    moved: bool = False


def encode(pos: Position) -> str:
    """Canonical transport only. This simulator models a trusted client."""
    raw = json.dumps(astuple(pos), ensure_ascii=True, separators=(",", ":")).encode()
    return "e1." + base64.urlsafe_b64encode(raw).decode("ascii")


def decode(cursor: str) -> Position:
    """Check wire shape. Query binding, bounds and retention are the pager's job."""
    if type(cursor) is not str or not cursor.startswith("e1."):
        raise InvalidCursor("format")
    try:
        data = json.loads(base64.b64decode(cursor[3:], altchars=b"-_", validate=True))
        if type(data) is not list or len(data) != 5:
            raise InvalidCursor("fields")
        p = Position(*data)
        if any(type(s) is not str for s in (p.space, p.start, p.last)):
            raise InvalidCursor("types")
        if p.stop is not None and type(p.stop) is not str:
            raise InvalidCursor("stop type")
        if type(p.version) is not int or p.version < 0 or encode(p) != cursor:
            raise InvalidCursor("wire value")
        return p
    except (ValueError, TypeError, RecursionError) as e:
        raise InvalidCursor("invalid position") from e


class Store:
    """Three servers. The optional script installs a replacement before a read."""

    def __init__(
        self,
        space: str,
        floor: int,
        committed: int,
        applied: tuple[int, int, int],
        history: tuple[tuple[Cell, ...], ...],
        width: int = 4,
        *,
        spans: tuple[Span, ...] = WHOLE,
        changes: tuple[Move, ...] = (),
    ) -> None:
        self._log: list[Read] = []
        self._points = 0
        self._changes = tuple(changes)
        if any(m.after_reads < 0 for m in self._changes):
            raise ValueError("change schedule")
        self._install(space, Layout(floor, committed, applied, history, width, spans), 0)

    def _install(self, space: str, layout: Layout, epoch: int) -> None:
        history, applied, width = layout.history, layout.applied, layout.width
        spans, floor, committed = layout.spans, layout.floor, layout.committed
        if len(history) != 3 or len(applied) != 3 or not 1 <= width <= 8:
            raise ValueError("layout")
        if not spans or spans[0].start != "" or spans[-1].stop is not None:
            raise ValueError("coverage")
        for i, span in enumerate(spans):
            if i and spans[i - 1].stop != span.start:
                raise ValueError("gap")
            if span.stop is not None and span.start >= span.stop:
                raise ValueError("empty span")
            if not span.owners or len(set(span.owners)) != len(span.owners) or not set(span.owners) <= set(SHARDS):
                raise ValueError("ownership")
        self._fence = Fence(space, floor, min(committed, *applied), epoch, spans)
        if not 0 <= floor <= self._fence.safe:
            raise ValueError("fence")
        self._width = width
        self._index: list[dict[str, list[Cell]]] = []
        self._keys: list[list[str]] = []
        for shard in history:
            index: dict[str, list[Cell]] = {}
            for cell in sorted(shard, key=lambda x: x.version, reverse=True):
                index.setdefault(cell.key, []).append(cell)
            self._index.append(index)
            self._keys.append(sorted(index))
        self._in_epoch = 0

    def barrier(self) -> Fence:
        """One safe cluster-wide cut plus the inclusive retention floor."""
        return self._fence

    @property
    def reads(self) -> tuple[Read, ...]:
        return tuple(self._log)

    @property
    def point_reads(self) -> int:
        return self._points

    def _check(self, shard: int, at: int) -> None:
        if shard not in SHARDS or not self._fence.floor <= at <= self._fence.safe:
            raise ValueError("shard or version")

    def _latest(self, shard: int, key: str, at: int) -> Cell | None:
        return next((c for c in self._index[shard].get(key, ()) if c.version <= at), None)

    def get(self, shard: int, key: str, at: int) -> Cell | None:
        """Existing point API. A visible deletion is a Cell, not a missing record."""
        self._check(shard, at)
        self._points += 1
        return self._latest(shard, key, at)

    def window(
        self, shard: int, *, at: int, start: str, stop: str | None, after: str | None,
        epoch: int | None = None,
    ) -> Window:
        """One physical read. Omit epoch only in legacy single-layout clients."""
        self._check(shard, at)
        fence = self._fence
        if epoch is not None and (type(epoch) is not int or epoch != fence.epoch):
            raise ValueError("stale routing epoch")
        if not any(s.start <= start and (s.stop is None or stop is not None and stop <= s.stop)
                   and shard in s.owners for s in fence.spans):
            raise ValueError("range not owned")
        if self._changes and self._in_epoch == self._changes[0].after_reads:
            movement, self._changes = self._changes[0], self._changes[1:]
            self._log.append(Read(shard, at, start, stop, after, 0, epoch, True))
            self._install(fence.space, movement.layout, fence.epoch + 1)
            raise LayoutChanged("refresh routing")
        self._in_epoch += 1
        keys = self._keys[shard]
        lo = bisect.bisect_left(keys, start)
        if after is not None:
            lo = max(lo, bisect.bisect_right(keys, after))
        hi = len(keys) if stop is None else bisect.bisect_left(keys, stop)
        end = min(lo + self._width, hi)
        seen = keys[lo:end]
        self._log.append(Read(shard, at, start, stop, after, len(seen), epoch))
        items = tuple(c for k in seen if (c := self._latest(shard, k, at)) is not None)
        return Window(items, seen[-1] if end < hi else None)
