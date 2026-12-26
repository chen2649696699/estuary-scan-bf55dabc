"""Public examples. Existing storage behavior must stay intact."""
import unittest

from estuary.core import Cell, Fence, Layout, LayoutChanged, Move, Position, Span, Store, Window, decode, encode


class StorageTests(unittest.TestCase):
    def setUp(self):
        self.source = Store(
            "salt", 1, 9, (8, 9, 6),
            ((Cell("a", 7, "soon"), Cell("b", 2, "B"), Cell("b", 5, None)),
             (Cell("b", 1, "stale"),), ()),
            width=1,
        )

    def test_barrier_and_points(self):
        self.assertEqual(self.source.barrier(), Fence("salt", 1, 6))
        self.assertEqual(self.source.get(0, "b", 4), Cell("b", 2, "B"))
        self.assertEqual(self.source.get(0, "b", 5), Cell("b", 5, None))
        self.assertIsNone(self.source.get(1, "unknown", 5))
        self.assertEqual(self.source.point_reads, 3)

    def test_filtered_physical_block(self):
        args = dict(at=6, start="", stop=None)
        self.assertEqual(self.source.window(0, after=None, **args), Window((), "a"))
        self.assertEqual(
            self.source.window(0, after="a", **args), Window((Cell("b", 5, None),), None)
        )
        self.assertEqual([r.examined for r in self.source.reads], [1, 1])

    def test_routing_epoch_and_split(self):
        a, z = Cell("a", 3, "A"), Cell("z", 2, "Z")
        spans = (Span("", "m", (2,)), Span("m", None, (1, 0)))
        split = Layout(1, 7, (7, 7, 7), ((), (z,), (a,)), 1, spans)
        db = Store("salt", 0, 5, (5, 5, 5), ((a,), (), (z,)), changes=(Move(1, split),))
        self.assertEqual(db.window(0, at=5, start="", stop=None, after=None, epoch=0).items, (a,))
        with self.assertRaises(LayoutChanged):
            db.window(1, at=5, start="", stop=None, after=None, epoch=0)
        self.assertTrue(db.reads[-1].moved)
        self.assertEqual(db.barrier(), Fence("salt", 1, 7, 1, spans))
        with self.assertRaises(ValueError):
            db.window(0, at=5, start="", stop="m", after=None, epoch=1)
        self.assertEqual(db.window(2, at=5, start="", stop="m", after=None, epoch=1).items, (a,))

    def test_position(self):
        p = Position("salt", 6, "", None, "b")
        self.assertEqual(decode(encode(p)), p)


if __name__ == "__main__":
    unittest.main()
