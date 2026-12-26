"""Reconstruct the reduced, four-key over-read from the unmodified Medium trial."""
import itertools
import json
import sys
import tempfile
from pathlib import Path

from calibrate import build_case
import cases
import grade
import spec

ROWS = (("a", 1, "A"), ("b", 1, "B"), ("y", 2, "Y"), ("z", 2, "Z"))


def sample(indices, continuation):
    history = [[ROWS[i] for i in indices if i < 2], [ROWS[i] for i in indices if i >= 2], []]
    img = cases.frame(history, committed=2, applied=(1, 2, 2), width=1, space="x")
    row = next(spec.plan(cases.scan("four-keys", "reduced", [img], (1,))))
    if continuation:
        row["after"] = "0"
        row["request"]["args"][3] = spec.position("x", 1, "", None, "0")
    return row


def run(root, continuation):
    caseset = [sample(which, continuation) for n in range(5) for which in itertools.combinations(range(4), n)]
    answers = grade.child(root, "calls", [c["request"] for c in caseset])
    result = []
    for case, answer in zip(caseset, answers):
        problem, detail = spec.audit(case, answer)
        result.append(problem)
    last = caseset[-1]
    data = answers[-1]
    return dict(request=last["request"], expected=last["expected"], frontier=last["frontier"], actual=data,
                violation=problem, detail=detail, failing_strict_subsets=sum(bool(q) for q in result[:-1]))


if __name__ == "__main__":
    evidence = {}
    for label in ("reference", "hydrogenmed"):
        with tempfile.TemporaryDirectory(prefix="estuary-witness-") as td:
            path = Path(td) / "repo"
            build_case(label, path)
            evidence[label] = [run(path, resume) for resume in (False, True)]
            for record in evidence[label]:
                assert record["failing_strict_subsets"] == 0
                assert record["violation"] == ("budget-shard-1" if label == "hydrogenmed" else None)
                assert all(record["actual"][k] == v for k, v in record["expected"].items())
    print(json.dumps(evidence, ensure_ascii=True, indent=2))
