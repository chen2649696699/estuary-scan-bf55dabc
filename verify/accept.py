"""Check the exact delivery and regenerate every quantitative result offline."""
import csv
import io
import json
import subprocess
import sys
import tempfile
from pathlib import Path

from build_prompt import ROOT, TASK
from calibrate import LABELS, run
from cuts import table
from export import PUBLIC, export
from extract import extract, NAMES
from manifest import check


def verify():
    if sys.version_info[:2] != (3, 12) or not __debug__:
        raise SystemExit("Use CPython 3.12 without -O.")
    check()
    for label in NAMES:
        extract(label)
    evidence = ROOT / "evidence"
    header = ["first_limit", "strategy", "last_key", "correct", "export_values"]
    stream = io.StringIO()
    csv.writer(stream, lineterminator="\n").writerows([header, *table()])
    assert stream.getvalue() == (evidence / "cuts.csv").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="estuary-audit-") as td:
        dest = Path(td) / "report"
        handoff = export(Path(td) / "learner")
        assert {p.relative_to(handoff).as_posix() for p in handoff.rglob("*") if p.is_file()} == set(PUBLIC)
        for name in PUBLIC:
            assert (handoff / name).read_bytes() == (TASK / name).read_bytes(), name
        run(dest, LABELS)
        assert (dest / "matrix.csv").read_bytes() == (evidence / "matrix.csv").read_bytes()
        for folder in ("reference", *NAMES):
            saved = evidence / folder if folder == "reference" else evidence / "model" / folder
            for name in ("score.json", "score.csv", "pages.csv"):
                assert (dest / folder / name).read_bytes() == (saved / name).read_bytes(), (folder, name)
            score = json.loads((dest / folder / "score.json").read_bytes())
            assert score["reward"] == float((dest / folder / "reward.txt").read_text(encoding="utf-8"))
        actual = subprocess.check_output([sys.executable, "-B", str(ROOT / "verify" / "witness.py")])
        assert json.loads(actual) == json.loads((evidence / "witness.json").read_bytes())
        if "--quick" not in sys.argv:
            got = subprocess.check_output([sys.executable, "-B", str(ROOT / "verify" / "stress.py")])
            assert json.loads(got) == json.loads((evidence / "stress.json").read_bytes())
    harbor = json.loads((evidence / "harbor.json").read_bytes())
    digest = harbor["runs"]["oracle"]["task_checksum"]
    assert len(digest) == 64 and all(c in "0123456789abcdef" for c in digest)
    for agent, reward in (("oracle", 1.0), ("nop", 0.0)):
        row = harbor["runs"][agent]
        assert row["task_checksum"] == digest
        assert row["reward"] == reward and row["exception"] is False and row["reward_valid"] is True
    print("PASS (saved Harbor results checked, no Docker build or new model inference)")


if __name__ == "__main__":
    verify()
