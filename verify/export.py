"""Export only the learner prompt and the build context to a new directory."""
import shutil
import sys
from pathlib import Path

from build_prompt import TASK

PUBLIC = ("instruction.md", "environment/Dockerfile", "environment/.dockerignore",
          "environment/worktree/demo.py", "environment/worktree/test_store.py",
          "environment/worktree/estuary/__init__.py", "environment/worktree/estuary/core.py",
          "environment/worktree/estuary/paging.py")


def export(path):
    path.mkdir(parents=True, exist_ok=False)
    for name in PUBLIC:
        target = path / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(TASK / name, target)
    return path


if __name__ == "__main__":
    export(Path(sys.argv[1]))
