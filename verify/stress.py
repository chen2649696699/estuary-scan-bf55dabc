"""Supplementary finite-state audit. No changes to the 100-point scoring rule."""
import itertools
import json
import sys
import tempfile
from pathlib import Path

from calibrate import build_case
from extract import NAMES
import cases
import grade
import spec

# For each key, supply relative shard, version, payload and a hand-labeled result
# at cut 4. None in the final column means logically absent, regardless of why.
STATES = (
    ((), None),
    (((0, 6, "future"),), None),
    (((1, 2, ""),), ""),
    (((2, 3, None),), None),
    (((0, 1, "old"), (1, 4, None)), None),
    (((1, 1, "stale"), (2, 3, None), (0, 4, "live")), "live"),
    (((2, 2, "v"), (1, 2, "v"), (0, 5, None)), "v"),
    (((0, 2, "a"), (0, 4, "b"), (0, 6, "c"), (2, 3, None)), "b"),
)


def samples():
    keys = ("", "a", "a\0")
    stop = "a\1"
    for indices in itertools.product(range(len(STATES)), repeat=3):
        states = [STATES[i] for i in indices]
        wanted = [[k, value] for k, (_, value) in zip(keys, states) if value is not None]
        for width, shift, limit in itertools.product((1, 2, 3), range(3), (1, 2)):
            left = wanted
            cursor = after = None
            for epoch in range(3):
                lanes = [[], [], []]
                for j, (k, (cells, _)) in enumerate(zip(keys, states)):
                    for home, version, payload in cells:
                        lane = (home + shift + j + epoch) % 3
                        lanes[lane].append([k, version, payload])
                    if epoch:
                        lanes[j].append([k, 7, "new" if j != 1 else None])
                lanes[0].append([stop, 2, "excluded"])
                image = cases.frame(lanes, floor=4 if epoch else 0, committed=9 if epoch else 4,
                                    applied=[9] * 3, width=width)
                size = limit if epoch == 0 else 3 - limit
                page, left = left[:size], left[size:]
                frontier = left[0][0] if left else None
                out = spec.position("delta", 4, "", stop, page[-1][0]) if left else None
                req = dict(image=image, args=["", stop, size, cursor])
                expected = dict(version=4, rows=page, cursor=out)
                yield dict(request=req, expected=expected, frontier=frontier, after=after, page=epoch,
                           states=indices, width=width, shift=shift, first_limit=limit)
                if not left:
                    break
                cursor, after = out, page[-1][0]


def check(root, variant):
    scans = pages = visits = calls = errors = 0
    witness = None
    for batch in itertools.batched(samples(), 576):
        out = grade.child(root, "calls", [c["request"] for c in batch], variant)
        assert len(out) == len(batch)
        for case, one in zip(batch, out):
            scans += case["page"] == 0
            pages += 1
            reason, _ = spec.audit(case, one)
            reads = one.pop("reads")
            one.pop("points")
            calls += len(reads)
            visits += sum(row[5] for row in reads)
            if one != case["expected"] or reason:
                errors += 1
                if witness is None:
                    witness = dict(case=case, actual=one, audit=reason)
    assert scans == 8 ** 3 * 3 * 3 * 2
    return dict(scans=scans, pages=pages, calls=calls, physical_keys=visits, failures=errors, first=witness)


if __name__ == "__main__":
    outputs = {}
    for label in ("reference", "second-algorithm", *NAMES):
        with tempfile.TemporaryDirectory(prefix="estuary-finite-") as td:
            work = Path(td) / "tree"
            build_case(label, work)
            outputs[label] = check(work, "good" if label == "second-algorithm" else "submission")
    print(json.dumps(outputs, indent=2))
    assert not outputs["reference"]["failures"] and not outputs["second-algorithm"]["failures"]
