"""After implementing paging, run python -B demo.py from this directory."""
from estuary.core import Cell, Layout, Move, Span, Store
from estuary.paging import Pager

a = Cell("a", 1, "A")
b = Cell("b", 2, "B")
c = Cell("c", 2, "C")
gone = Cell("b", 3, None)
first = Store("paper", 1, 4, (4, 3, 4), ((b, c), (a,), (gone,)), width=1)
p = Pager(first).scan_page("", None, 1)
print(p)
next_host = Store(
    "paper", 2, 6, (6, 6, 6),
    ((Cell("ab", 5, "new"),), (a, b, c), (gone, Cell("c", 6, "late"))),
    changes=(Move(1, Layout(
        3, 7, (7, 7, 7),
        ((c, Cell("c", 6, "late")), (a, b, Cell("ab", 5, "new")), (gone,)),
        width=2,
        spans=(Span("", "c", (1, 2)), Span("c", None, (0,))),
    )),),
)
print(Pager(next_host).scan_page("", None, 8, p.cursor))
