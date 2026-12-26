"""Verify the byte inventory, provenance and rebuildable reference patch."""
import csv
import difflib
import hashlib
import io
import sys
from pathlib import Path

from build_prompt import ROOT, TASK, TREE

INDEX = ROOT / "sources.csv"


def files():
    for p in sorted(ROOT.rglob("*")):
        local = p.relative_to(ROOT)
        if ".git" in local.parts or "__pycache__" in local.parts or p.name == ".DS_Store":
            continue
        if p.is_symlink():
            raise ValueError("symlinks are not distributed")
        if p.is_file() and p != INDEX:
            yield local.as_posix(), p


def source(name):
    if name.startswith("evidence/model/") and name.endswith("/response.txt"):
        from extract import NAMES
        return "generated evaluation output", NAMES[name.split("/")[2]], "trial", "verbatim model answer"
    if name.startswith("evidence/model/") and name.endswith("/metadata.json"):
        return "selected CLI fields and measured digests", "Antigravity CLI 1.6.4", "order", "trial identity"
    if name == "evidence/model/input.txt":
        return "generated from learner files", "verify/build_prompt.py", "order", "frozen model input"
    if name in {"evidence/harbor.json", "evidence/harbor-stdout.txt"}:
        return "observations", "Harbor 0.31.0", "order", "selected fields from isolated runs"
    if name.startswith("evidence/") and name.endswith((".json", ".csv", ".txt")):
        return "generated records", "CPython 3.12.16", "order", "replay or test result"
    if name == "reference.patch":
        return "generated from original sources", "verify/manifest.py", "order", "reference diff"
    if name.startswith("estuary-scan/environment/"):
        return "original", "Estuary 1.0", "order", "starting environment"
    if name.startswith("estuary-scan/solution/"):
        return "original", "Estuary 1.0", "order", "reference implementation or tests"
    if name.startswith("estuary-scan/tests/"):
        return "original", "Estuary 1.0", "order", "synthetic events or scorer"
    if name.startswith("verify/"):
        return "original", "Estuary 1.0", "order", "audit utility"
    return "original", "Estuary 1.0", "order", "specification or accompanying documentation"


def inventory():
    stream = io.StringIO()
    out = csv.writer(stream, lineterminator="\n")
    out.writerow(["path", "bytes", "sha256", "provenance", "source_or_version", "rights_in_RIGHTS_md", "purpose"])
    for name, path in files():
        raw = path.read_bytes()
        out.writerow([name, len(raw), hashlib.sha256(raw).hexdigest(), *source(name)])
    return stream.getvalue().encode("utf-8")


def patch():
    text = []
    for name in ("estuary/paging.py", "test_paging.py"):
        src = TREE / name
        solution = TASK / "solution" / src.name
        old = src.read_text(encoding="utf-8").splitlines(keepends=True) if src.exists() else []
        new = solution.read_text(encoding="utf-8").splitlines(keepends=True)
        text.append(f"diff --git a/{name} b/{name}\n")
        if not src.exists():
            text.append("new file mode 100644\n")
        text.extend(difflib.unified_diff(old, new, "a/" + name if src.exists() else "/dev/null", "b/" + name))
    return "".join(text).encode("utf-8")


def check():
    if INDEX.read_bytes() != inventory():
        raise ValueError("source inventory differs from the files present")
    if (ROOT / "reference.patch").read_bytes() != patch():
        raise ValueError("reference patch mismatch")
    print("Inventory verified:", sum(1 for _ in files()), "files plus sources.csv")


if __name__ == "__main__":
    check()
