"""Regression examples that depend only on Estuary's public interface."""
import unittest

from estuary.core import (
    Cell,
    InvalidCursor,
    Layout,
    Move,
    Page,
    Position,
    ScanUnstable,
    SnapshotExpired,
    Span,
    Store,
    decode,
    encode,
)
from estuary.paging import Pager


def host(*lanes, safe=5, floor=0, width=2):
    return Store("bay", floor, safe + 1, (safe + 1, safe, safe + 1), tuple(lanes), width=width)


class PagingTests(unittest.TestCase):
    def test_cut_survives_move_and_edited_values(self):
        a, b, c = Cell("a", 1, "A"), Cell("b", 4, "old"), Cell("c", 2, "C")
        one = Pager(host((b,), (a,), (c,))).scan_page("a", "d", 1)
        self.assertEqual(one.rows, (("a", "A"),))
        self.assertEqual(decode(one.cursor), Position("bay", 5, "a", "d", "a"))
        later = host(
            (Cell("b", 6, "changed"), Cell("ab", 7, "new")),
            (a, b, c),
            (Cell("c", 8, None), c),
            safe=9,
            floor=5,
        )
        two = Pager(later).scan_page("a", "d", 8, one.cursor)
        self.assertEqual(two, Page(5, (("b", "old"), ("c", "C")), None))

    def test_deletion_beats_a_stale_copy(self):
        db = host((Cell("x", 3, "old"),), (Cell("x", 4, None),), (Cell("z", 1, ""),))
        self.assertEqual(Pager(db).scan_page("", None, 3), Page(5, (("z", ""),), None))

    def test_half_open_and_sorted(self):
        db = host((Cell("c", 3, "out"),), (Cell("b", 1, "y"),), (Cell("a", 4, "x"),))
        self.assertEqual(Pager(db).scan_page("a", "c", 3).rows, (("a", "x"), ("b", "y")))

    def test_exact_terminal_page_even_with_deleted_tail(self):
        db = host((Cell("a", 1, ""), Cell("z", 5, None)), (), (), width=1)
        self.assertEqual(Pager(db).scan_page("", None, 1), Page(5, (("a", ""),), None))

    def test_filtered_block_and_empty_key(self):
        db = host((Cell("", 1, "blank"),), (), (Cell("a", 6, "later"), Cell("b", 2, "B")), width=1)
        first = Pager(db).scan_page("", None, 1)
        self.assertEqual(decode(first.cursor).last, "")
        self.assertEqual(Pager(db).scan_page("", None, 2, first.cursor).rows, (("b", "B"),))

    def test_do_not_chase_a_future_only_tail(self):
        tail = tuple(Cell(f"z{i:04d}", 6, "later") for i in range(400))
        db = host((Cell("a", 1, "A"), Cell("b", 1, "B")), (), tail, width=1)
        self.assertEqual(Pager(db).scan_page("", None, 1).rows, (("a", "A"),))
        self.assertLessEqual(sum(r.examined for r in db.reads if r.shard == 2), 1)

    def test_bad_binding_precedes_expiry(self):
        db = host((), (), (), floor=3)
        old = encode(Position("bay", 2, "", None, "a"))
        with self.assertRaises(InvalidCursor):
            Pager(db).scan_page("b", None, 1, old)
        with self.assertRaises(SnapshotExpired):
            Pager(db).scan_page("", None, 1, old)
        with self.assertRaises(ValueError):
            Pager(db).scan_page("", None, True)
        self.assertEqual(db.reads, ())

    def test_split_mid_page_keeps_first_cut(self):
        a, b, c = Cell("a", 1, "a"), Cell("b", 2, "B"), Cell("c", 2, "c")
        split = (Span("", "b", (0,)), Span("b", None, (1, 2)))
        target = Layout(2, 6, (6, 6, 6), ((a, Cell("b", 3, "retired")), (b, c), (Cell("b", 5, None),)),
                        width=1, spans=split)
        db = Store("bay", 1, 4, (4, 4, 4), ((a, b, c), (), ()), width=1, changes=(Move(3, target),))
        page = Pager(db).scan_page("", None, 8)
        self.assertEqual(page, Page(4, (("a", "a"), ("b", "B"), ("c", "c")), None))

    def test_exactly_two_changes_are_allowed(self):
        h = ((Cell("a", 1, "v"),), (), ())
        later = Layout(1, 5, (5, 5, 5), h)
        moves = (Move(0, later), Move(0, later))
        db = Store("bay", 1, 3, (3, 3, 3), h, changes=moves)
        try:
            page = Pager(db).scan_page("", None, 1)
        except ScanUnstable:
            self.fail("two changes must still allow one final attempt")
        self.assertEqual(page, Page(3, (("a", "v"),), None))

    def test_third_change_aborts(self):
        h = ((Cell("a", 1, "v"),), (), ())
        later = Layout(1, 5, (5, 5, 5), h)
        db = Store("bay", 1, 3, (3, 3, 3), h, changes=(Move(0, later),) * 3)
        with self.assertRaises(ScanUnstable):
            Pager(db).scan_page("", None, 1)

    def test_expiry_during_retry(self):
        h = ((Cell("a", 1, "v"),), (), ())
        later = Layout(4, 5, (5, 5, 5), h)
        db = Store("bay", 1, 3, (3, 3, 3), h, changes=(Move(0, later),))
        with self.assertRaises(SnapshotExpired):
            Pager(db).scan_page("", None, 1)

    def test_empty_range_is_not_an_escape_from_validation(self):
        with self.assertRaises(InvalidCursor):
            Pager(host((), (), ())).scan_page("c", "c", 2, "bad")

    def test_gap_before_visible_key_is_not_exhaustion(self):
        db = host((Cell("c", 1, "C"),), (), (Cell("a", 6, "hidden"), Cell("b", 3, "B")), width=1)
        one = Pager(db).scan_page("", None, 1)
        self.assertEqual(one.rows, (("b", "B"),))
        self.assertIsNotNone(one.cursor)
