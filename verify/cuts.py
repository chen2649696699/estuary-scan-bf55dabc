"""Seven counterfactual page boundaries on the same fixed journal as the grader."""
import bisect
import csv
import json
import sys
from pathlib import Path

from build_prompt import TASK

sys.path.insert(0, str(TASK / "tests"))
from cases import cut
from spec import view


def table():
    box = json.loads((TASK / "tests" / "events.json").read_text(encoding="utf-8"))
    first, next_host = box["images"][:2]
    cut0 = cut(first)
    before = view(box["journal"], cut0, "", None)
    copies = [e for lane in next_host["history"] for e in lane]
    latest = view(copies, cut(next_host), "", None)
    keys = [k for k, _ in latest]
    errors = {k: 0 for k in ["offset", "last", "pinned"]}
    for n in range(1, len(before)):
        anchor = before[n - 1][0]
        for mode, remainder in (
            ("offset", latest[n:]),
            ("last", latest[bisect.bisect_right(keys, anchor):]),
            ("pinned", view(copies, cut0, "", None, after=anchor)),
        ):
            full = before[:n] + remainder
            errors[mode] += full != before
            yield [n, mode, anchor, full == before, " ".join(v for _, v in full)]
    assert errors == dict(offset=7, last=7, pinned=0)


if __name__ == "__main__":
    dest = csv.writer(sys.stdout, lineterminator="\n")
    dest.writerow(["first_limit", "strategy", "last_key", "correct", "export_values"])
    dest.writerows(table())
