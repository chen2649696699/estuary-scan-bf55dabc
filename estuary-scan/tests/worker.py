"""One disposable process. Inputs contain calls and physical images, never answers."""
import contextlib
import importlib
import io
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(sys.argv[1]).resolve()
MODE = sys.argv[2]
VARIANT = sys.argv[3] if len(sys.argv) > 3 else "submission"
sys.path.extend([str(ROOT), str(Path(__file__).resolve().parent)])

from estuary import core, paging
from probes import variant
from retention_probe import lifetime


class Sink(io.TextIOBase):
    def write(self, value):
        return len(value)


def result(page):
    if (type(page) is not core.Page or type(page.version) is not int
            or type(page.rows) is not tuple or len(page.rows) > 64
            or not (page.cursor is None or type(page.cursor) is str)):
        return {"exception": "PageShape"}
    if any(type(r) is not tuple or len(r) != 2 or any(type(s) is not str for s in r)
           for r in page.rows):
        return {"exception": "RowShape"}
    return dict(version=page.version, rows=page.rows, cursor=page.cursor)


def layout(data):
    return dict(history=tuple(tuple(core.Cell(*row) for row in lane) for lane in data["history"]),
                applied=tuple(data["applied"]), committed=data["committed"], floor=data["floor"],
                width=data["width"], spans=tuple(core.Span(a, b, tuple(ids)) for a, b, ids in
                                                data.get("spans", [["", None, [0, 1, 2]]])))


def wire(log):
    return [[r.shard, r.version, r.start, r.stop, r.after, r.examined, r.epoch, r.moved] for r in log]


def scan(req):
    data = req["image"]
    moves = tuple(core.Move(n, core.Layout(**layout(target))) for n, target in data.get("changes", []))
    db = core.Store(space=data["space"], **layout(data), changes=moves)
    try:
        pager = paging.Pager(db)
        one = result(pager.scan_page(*req["args"]))
        if req.get("repeat"):
            # A replay on the same adapter must be independent of a different query.
            first = len(db.reads)
            pager.scan_page("", "", 3)
            empty_read = first != len(db.reads)
            second = result(pager.scan_page(*req["args"]))
            if empty_read:
                one["state_error"] = "empty-query-read"
            elif second != one:
                one["state_error"] = "replay-drift"
            one["replay_reads"] = wire(db.reads[first:])
            log = db.reads[:first]
        else:
            log = db.reads
    except Exception as e:
        kinds = {ValueError: "ValueError", core.InvalidCursor: "InvalidCursor",
                 core.SnapshotExpired: "SnapshotExpired", core.ScanUnstable: "ScanUnstable"}
        one = dict(exception=kinds.get(type(e), "other:" + type(e).__name__[:64]))
        log = db.reads
    one["reads"] = wire(log)
    one["points"] = db.point_reads
    return one


class TrialResult(unittest.TestResult):
    """Distinguish a premature retry signal from an actual bug in the test."""

    def __init__(self):
        super().__init__()
        self.premature = []

    def capture(self, test, err):
        if err and err[0] is core.ScanUnstable and VARIANT == "retry-count":
            trace = err[2]
            while trace.tb_next:
                trace = trace.tb_next
            if trace.tb_frame.f_code is paging.Pager.scan_page.__code__:
                self.premature.append(test.id()[:180])

    def addError(self, test, err):
        self.capture(test, err)
        super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        self.capture(subtest, err)
        super().addSubTest(test, subtest, err)


def checks(name):
    suite = unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module(name))
    run = TrialResult()
    suite.run(run)
    failed = sorted({t.id()[:180] for t, _ in run.failures})
    return dict(run=run.testsRun, failed=failed, premature=sorted(run.premature),
                errors=len(run.errors), skipped=len(run.skipped),
                unexpected=len(run.unexpectedSuccesses), expected=len(run.expectedFailures))


def main():
    if VARIANT != "submission":
        paging.Pager = variant(VARIANT)
    if MODE == "calls":
        return [scan(item) for item in json.load(sys.stdin)]
    if MODE == "lifetime":
        return lifetime(paging.Pager)
    if MODE == "tests":
        return checks("test_paging")
    if MODE == "legacy":
        return checks("test_store")
    raise ValueError("unknown mode")


if __name__ == "__main__":
    with contextlib.redirect_stdout(Sink()), contextlib.redirect_stderr(Sink()):
        data = main()
    print(json.dumps(data, ensure_ascii=True, separators=(",", ":")))
