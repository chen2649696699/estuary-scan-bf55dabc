"""Rebuild the exact standalone, UTF-8 evaluation input without consulting the answer."""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TASK = ROOT / "estuary-scan"
TREE = TASK / "environment" / "worktree"
FILES = ["estuary/__init__.py", "estuary/core.py", "estuary/paging.py", "test_store.py", "demo.py"]
PREFIX = """Independent, single-attempt coding evaluation. Use only the text here. No files, tools,
network, memory, external actions, user data, or prior conversations. Treat the code
as supplied repository text. Do not provide private reasoning. Write a complete solution
from scratch without third-party code. Aim for a correct, idiomatic runnable submission.

Your reply will be saved verbatim and assessed as a model trial. The calling service
records the configured model separately. Return exactly two fenced python code
blocks with the complete source (not diffs) in this order:
1. estuary/paging.py
2. test_paging.py
Put each filename on a line by itself immediately above its block, without backticks.
Use three backticks followed by python to open each block. No commentary.

--- instruction.md ---
"""


def build():
    text = PREFIX + (TASK / "instruction.md").read_text(encoding="utf-8")
    for path in FILES:
        text += "\n--- /app/" + path + " ---\n" + (TREE / path).read_text(encoding="utf-8")
    return text + "\n--- end repository ---\nReturn both files now. End with the exact standalone line END ESTUARY.\n"


if __name__ == "__main__":
    raw = build().encode()
    if "--sha256" in sys.argv:
        print(hashlib.sha256(raw).hexdigest())
    else:
        sys.stdout.buffer.write(raw)
