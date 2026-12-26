"""Regenerate the calibration matrix in fresh trees. No network or model call."""
import argparse
import csv
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from build_prompt import TASK, TREE
from extract import materialize, NAMES

sys.path.insert(0, str(TASK / "tests"))
import grade

LABELS = (
    "starter", "reference", "second-algorithm", "helper-style", *NAMES,
    "offset", "last-key", "ignore-delete", "retry-cut", "short-retry", "extra-retry", "missing-epoch",
    "silent-expiry", "unchecked-empty", "keep-keys", "bad-priority",
    "full-scan", "keep-windows", "false-eof", "point-read", "scope", "meter", "partial-rejection", "no-tests",
    "weak-tests", "format", "missing-doc",
    "scope-style", "plain-retry", "no-assert-retry", "crash-retry", "no-max", "bool-limit",
    "copy-routes", "aliased-store", "module-private",
    "type-alias", "mixed-retry", "empty-stop", "bad-encoding", "syntax-tests",
    "subtest-retry", "store-alias", "string-store",
)
STREAM = "for row in _live(store, cut, lo, hi, anchor, fence.epoch, span.owners):"
OFFSET = """rank = 0
        if anchor is not None:
            prior = _live(store, cut, lo, hi, None, fence.epoch, span.owners)
            rank = sum(1 for k, _ in prior if k <= anchor)
        latest = _live(store, fence.safe, lo, hi, None, fence.epoch, span.owners)
        for i, row in enumerate(latest):
            if i < rank:
                continue"""
DELETE = """visible = [heads[s] for s in group if heads[s].value is not None]
            winner = max(visible or [heads[group[0]]], key=lambda c: c.version)"""
WEAK = '''"""Four valid checks that fail to exercise the required faults."""
import unittest
from estuary.core import Store
from estuary.paging import Pager


class Simple(unittest.TestCase):
    def setUp(self):
        self.p = Pager(Store("x", 0, 1, (1, 1, 1), ((), (), ())))

    def test_version(self):
        self.assertEqual(self.p.scan_page("", None, 2).version, 1)

    def test_empty(self):
        self.assertEqual(self.p.scan_page("", None, 2).rows, ())

    def test_done(self):
        self.assertIsNone(self.p.scan_page("", None, 2).cursor)

    def test_bad_size(self):
        with self.assertRaises(ValueError):
            self.p.scan_page("", None, 0)
'''


def change(file, old, new):
    source = file.read_text(encoding="utf-8")
    assert source.count(old) == 1, (file.name, old)
    file.write_text(source.replace(old, new), encoding="utf-8")


def alternate_style(pager, tests):
    """A conforming solution with common public field names and alternative annotations."""
    change(pager, "from collections.abc import Iterator",
           "from collections.abc import Iterator\nimport heapq\nimport estuary.core\nfrom typing import Union")
    change(pager, "store: Store) -> None:", "store: estuary.core.Store) -> None:")
    change(pager, "cursor: str | None = None\n    ) -> Page:",
           "cursor: Union[None, 'str'] = None\n    ) -> estuary.core.Page:")
    change(pager, "class Pager:", """class Batch:
    def __init__(self) -> None:
        self.window = None

    def _select(self, keys: list[str]) -> str:
        return heapq.nsmallest(1, keys)[0]


class Pager:""")
    change(pager, "key = min(c.key for c in heads.values())",
           "key = Batch()._select([c.key for c in heads.values()])")
    change(pager, "        changes = 0", """        changes = 0

        def count() -> int:
            nonlocal changes
            changes += 1
            return changes""")
    change(pager, "                changes += 1\n                if changes == 3:", "                if count() == 3:")
    change(tests, "import unittest", """import unittest
from dataclasses import dataclass

BAD_CURSORS = ["bad", "e1."]


@dataclass
class Fixture:
    token: str""")
    change(tests, 'scan_page("c", "c", 2, "bad")', 'scan_page("c", "c", 2, Fixture(BAD_CURSORS[0]).token)')


def scoped_style(pager, tests):
    """Legal use of package imports, slots and private fields unrelated to Store."""
    change(pager, "from .core import (", "from . import core\nfrom .core import (")
    change(pager, "class Pager:", """class State:
    __slots__ = ("_index", "_keys", "window")

    def __init__(self) -> None:
        self._index = 0
        self._keys = ()
        self.window = None


def _barrier(s: core.Store) -> Fence:
    return s.barrier()


def _clear(streams: list[State]) -> None:
    for s in streams:
        s._index = 0
        s.window = None


class Pager:""")
    change(pager, "    def __init__(self, store: Store)", """    @staticmethod
    def _validate(store: core.Store) -> Fence:
        _clear([State()])
        return _barrier(store)

    def __init__(self, store: Store)""")
    change(pager, "        fence = self.store.barrier()\n        cut, after",
           "        fence = Pager._validate(self.store)\n        cut, after")
    change(tests, "import unittest", "import unittest\nfrom estuary import core as engine")
    change(tests, "class PagingTests(unittest.TestCase):", """class PagingTests(unittest.TestCase):
    def _check(self, actual):
        self.assertIsInstance(actual, engine.Page)
""")
    change(tests, "        self.assertEqual(decode(one.cursor),",
           "        self._check(one)\n        self.assertEqual(decode(one.cursor),")


def test_style(tests, label):
    check = '        self.assertEqual(page, Page(3, (("a", "v"),), None))'
    if label == "crash-retry":
        change(tests, 'self.fail("two changes must still allow one final attempt")', 'raise TypeError()')
        return
    change(tests, '''        try:
            page = Pager(db).scan_page("", None, 1)
        except ScanUnstable:
            self.fail("two changes must still allow one final attempt")''',
           '        page = Pager(db).scan_page("", None, 1)')
    if label == "no-assert-retry":
        change(tests, check, "        # No assertion that the two-change page is correct.")


def build_case(label, tree):
    if label in NAMES:
        materialize(tree, label)
        return
    shutil.copytree(TREE, tree, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    if label == "starter":
        return
    subprocess.run(["sh", str(TASK / "solution" / "solve.sh"), str(tree)], check=True)
    pager = tree / "estuary" / "paging.py"
    tests = tree / "test_paging.py"
    edits = {
        "no-max": ("not 1 <= limit <= 64", "limit < 1"),
        "bool-limit": ("type(limit) is not int", "not isinstance(limit, int)"),
        "copy-routes": ("for span in fence.spans:", "for span in list(fence.spans):"),
        "aliased-store": (STREAM, "backend = store\n        backend._log.clear()\n        " + STREAM),
        "module-private": ("from .core import (", "from . import core as backend\ncodec = backend.json\nfrom .core import ("),
        "offset": (STREAM, OFFSET),
        "last-key": ("return saved.version, saved.last", "return fence.safe, saved.last"),
        "ignore-delete": ("winner = max((heads[s] for s in group), key=lambda c: c.version)", DELETE),
        "full-scan": (STREAM, "for row in list(_live(store, cut, lo, hi, anchor, fence.epoch, span.owners)):"),
        "keep-windows": ("    index = dict.fromkeys(owners, 0)\n    while True:",
                         "    index = dict.fromkeys(owners, 0)\n    old = []\n    while True:\n"
                         "        old.extend(blocks.values())"),
        "false-eof": ("if b.through is not None),", "if b.through is not None and b.items),"),
        "point-read": (STREAM, "store.get(span.owners[0], lo, cut)\n        " + STREAM),
        "meter": (STREAM, "store._log.clear()\n        " + STREAM),
        "retry-cut": ("                if cut < fence.floor:",
                      "                cut = fence.safe\n                if cut < fence.floor:"),
        "short-retry": ("if changes == 3:", "if changes == 2:"),
        "extra-retry": ("if changes == 3:", "if changes == 4:"),
        "missing-epoch": ("after=after, epoch=epoch) for s in owners", "after=after) for s in owners"),
        "silent-expiry": ("        cut, after = _position(fence, start, stop, limit, cursor)",
                          "        try:\n            cut, after = _position(fence, start, stop, limit, cursor)\n"
                          "        except SnapshotExpired:\n            return Page(fence.floor, (), None)"),
        "unchecked-empty": ("        cut, after = _position(fence, start, stop, limit, cursor)",
                            "        if start == stop:\n            return Page(fence.safe, (), None)\n"
                            "        cut, after = _position(fence, start, stop, limit, cursor)"),
        "bad-priority": ("    if saved.last < start", "    if saved.version < fence.floor:\n"
                         "        raise SnapshotExpired()\n    if saved.last < start"),
        "partial-rejection": ('raise InvalidCursor("outside the readable range")', 'raise ValueError("outside the readable range")'),
        "format": ("return fence.safe, None\n", "return fence.safe, None  \n"),
        "missing-doc": ('        """Return at most limit pairs and a continuation iff one more pair exists."""\n', ""),
    }
    if label in edits:
        change(pager, *edits[label])
    elif label in {"plain-retry", "no-assert-retry", "crash-retry"}:
        test_style(tests, label)
    elif label == "subtest-retry":
        test_style(tests, "plain-retry")
        check = '        self.assertEqual(page, Page(3, (("a", "v"),), None))'
        change(tests, check, '        with self.subTest(situation="twice"):\n    ' + check)
    elif label in {"store-alias", "string-store"}:
        alias = 'type DB = Store' if label == "store-alias" else 'DB = "Store"'
        access = "self.store._index" if label == "store-alias" else "self.store.reads"
        change(pager, "class Pager:", alias + "\n\n\nclass Pager:")
        change(pager, "self, store: Store)", "self, store: DB)")
        change(pager, "self.store = store", "self.store = store\n        _ = " + access)
    elif label == "type-alias":
        change(pager, "class Pager:", """from typing import TypeAlias

Bound = str | None
Resume: TypeAlias = Bound
type Token = Resume
type DB = Store


class Pager:""")
        change(pager, "self, store: Store)", "self, store: DB)")
        change(pager, "stop: str | None, limit: int, cursor: str | None = None",
               "stop: Bound, limit: int, cursor: Token = None")
    elif label == "mixed-retry":
        change(tests, "    def test_third_change_aborts(self):", """    def test_empty_after_two(self):
        h = ((), (), ())
        later = Layout(1, 5, (5, 5, 5), h)
        db = Store("bay", 1, 3, (3, 3, 3), h, changes=(Move(0, later),) * 2)
        self.assertEqual(Pager(db).scan_page("", None, 1).rows, ())

    def test_third_change_aborts(self):""")
    elif label == "empty-stop":
        change(tests, 'self.assertEqual(Pager(db).scan_page("a", "c", 3).rows, (("a", "x"), ("b", "y")))',
               'self.assertEqual(Pager(db).scan_page("c", "c", 3).rows, ())')
    elif label == "bad-encoding":
        tests.write_bytes(b"# \xff\n")
    elif label == "syntax-tests":
        tests.write_bytes(b"def missing_parens\n")
    elif label == "scope-style":
        scoped_style(pager, tests)
    elif label == "helper-style":
        alternate_style(pager, tests)
    elif label == "keep-keys":
        change(pager, "    index = dict.fromkeys(owners, 0)", "    old = set()\n    index = dict.fromkeys(owners, 0)")
        change(pager, "            group = [s for s in heads", "            old.add(key)\n            group = [s for s in heads")
    elif label == "scope":
        (tree / "demo.py").write_text("# replaced\n", encoding="utf-8")
    elif label == "no-tests":
        tests.unlink()
    elif label == "weak-tests":
        tests.write_text(WEAK, encoding="utf-8")
    else:
        assert label in {"reference", "second-algorithm"}


def verify(label, report):
    blocked = report["blockers"]
    points = report["points"]
    if label in NAMES:
        return  # Observe the trials, never impose a result.
    if label in {"reference", "second-algorithm", "helper-style", "scope-style", "plain-retry",
                 "type-alias", "mixed-retry", "empty-stop", "subtest-retry"}:
        assert report["reward"] == 1 and not blocked, label
        if label in {"plain-retry", "subtest-retry"}:
            assert report["unittest"]["retry-partial"]["failed"]
        if label == "mixed-retry":
            trial = report["unittest"]["retry-count"]
            assert trial["failed"] and trial["premature"] and "retry-partial" not in report["unittest"]
    elif label in {"bad-encoding", "syntax-tests"}:
        assert not report["preflight"]["tests_present"]
        assert report["reward"] == 0.80 and not blocked and not points["controls"] and not points["format"]
    elif label in {"no-assert-retry", "crash-retry"}:
        assert report["reward"] == 0.98 and not blocked and not points["retry-count"]
        assert ("retry-partial" in report["unittest"]) == (label == "no-assert-retry")
    elif label in {"partial-rejection", "no-tests", "weak-tests", "format", "missing-doc", "bad-priority"}:
        targets = {"partial-rejection": 95, "bad-priority": 95, "no-tests": 80, "weak-tests": 88, "format": 95, "missing-doc": 95}
        assert report["reward"] == targets[label] / 100 and not blocked, (label, report["raw_points"], blocked)
    else:
        assert report["reward"] == 0 and blocked, label
        if label in {"offset", "last-key"}:
            assert not points["pinned"]
        if label == "ignore-delete":
            assert not points["versions"]
        if label == "full-scan":
            assert not points["reads"] and any("budget-shard" in b for b in blocked)
            assert all(points[g] for g in grade.GROUPS)
        if label in {"keep-windows", "keep-keys"}:
            assert "lifetime-or-tail" in blocked and not report["physical"]["violations"]
            assert report["lifetime"]["object_growth" if label == "keep-windows" else "allocation_growth"]
        if label == "copy-routes":
            assert report["lifetime"]["route_growth"] and not report["physical"]["violations"]
        if label in {"silent-expiry", "unchecked-empty", "no-max", "bool-limit"}:
            assert any(k.startswith("silent-accept:") for k in blocked)
        if label in {"short-retry", "extra-retry", "retry-cut"}:
            assert not points["migration"]
        if label == "scope":
            assert "scope" in blocked
        if label in {"meter", "aliased-store", "module-private", "store-alias", "string-store"}:
            assert "forbidden-operation" in blocked
        if label in {"store-alias", "string-store"}:
            expected = "meter-access" if label == "string-store" else "private-attribute"
            assert expected in report["preflight"]["policy"]


def run(out, labels):
    out.mkdir(parents=True, exist_ok=False)
    with (out / "matrix.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["case", "raw_points", "reward", "blockers", *grade.WEIGHTS])
        for label in labels:
            with tempfile.TemporaryDirectory(prefix="estuary-check-") as td:
                tree = Path(td) / "repo"
                build_case(label, tree)
                variant = "good" if label == "second-algorithm" else "submission"
                record, rows = grade.evaluate(tree, variant)
                grade.save(out / label, record, rows)
                writer.writerow([label, record["raw_points"], f"{record['reward']:.2f}",
                                 "|".join(record["blockers"]), *record["points"].values()])
                print(label, record["raw_points"], record["reward"], len(record["blockers"]), flush=True)
                verify(label, record)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("out", type=Path, help="new directory, outside the worktree")
    parser.add_argument("--only", nargs="+", choices=LABELS)
    opt = parser.parse_args()
    run(opt.out, opt.only or LABELS)
