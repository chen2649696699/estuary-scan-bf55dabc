"""Extract byte-exact Python blocks from one complete, unmodified trial."""
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from build_prompt import ROOT, TREE, build

MODEL = ROOT / "evidence" / "model"
PROMPT = "fb96425412b126e22715ed0de7ca136d17783824a04006829bcc479608d554b6"
NAMES = {
    "hydrogen": "gemini-4-hydrogen-xhigh", "helium": "gemini-helium-xhigh",
    "hydrogenmed": "gemini-4-hydrogen-medium", "heliummed": "gemini-helium-medium",
}


def extract(label="hydrogen"):
    model = NAMES[label]
    prompt = (MODEL / "input.txt").read_bytes()
    meta = json.loads((MODEL / label / "metadata.json").read_text(encoding="utf-8"))
    reply = (MODEL / label / "response.txt").read_bytes()
    if prompt != build().encode() or hashlib.sha256(prompt).hexdigest() != PROMPT:
        raise ValueError("agent input differs from the frozen task")
    if not (meta["init_model"] == meta["requested_model"] == model and meta["num_turns"] == 1
            and meta["status"] == "SUCCESS" and meta["input_sha256"] == PROMPT
            and meta["effort"] == model.rsplit("-", 1)[1]
            and meta["step_types"] == ["agent_response", "user_input"]):
        raise ValueError("trial identity or scope changed")
    if hashlib.sha256(reply).hexdigest() != meta["response_sha256"] or len(reply) != meta["response_bytes"]:
        raise ValueError("response changed")
    found = re.findall(rb"(?ms)^\x60{3}python[ \t]*\n(.*?)^\x60{3}[ \t]*(?:\n|\Z)", reply)
    headers = re.findall(rb"(?m)^([^\n]+)\n^\x60{3}python[ \t]*$", reply)
    names = ("estuary/paging.py", "test_paging.py")
    if (len(found) != 2 or headers != [n.encode() for n in names]
            or reply.rstrip().splitlines()[-1:] != [b"END ESTUARY"]):
        raise ValueError("incomplete trial response or unexpected file labels")
    return dict(zip(names, found))


def materialize(out, label="hydrogen"):
    files = extract(label)
    shutil.copytree(TREE, out, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
    for name, body in files.items():
        (out / name).write_bytes(body)


if __name__ == "__main__":
    materialize(Path(sys.argv[1]), sys.argv[2] if len(sys.argv) > 2 else "hydrogen")
