"""Cluster range export. Implement Pager.scan_page without changing the store."""

from .core import Page, Store


class Pager:
    def __init__(self, store: Store) -> None:
        self.store = store

    def scan_page(
        self, start: str, stop: str | None, limit: int, cursor: str | None = None
    ) -> Page:
        """Return the next ascending page of a version-pinned half-open scan."""
        raise NotImplementedError("cross-shard scan is not implemented")
