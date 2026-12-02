"""The scope guard: a coder's change may touch only the files its task lists, in the way it lists them, plus the
task's acceptance test files. Checked in code against `git diff --name-status`, never trusted to the model.
"""

from __future__ import annotations

from gpai.models.tasks import TaskSpec

# git's status letters for the kinds a task declares
_KIND = {"M": "edit", "A": "create", "D": "delete"}


def parse_name_status(output: str) -> list[tuple[str, str]]:
    """`git diff --name-status --no-renames` lines -> (status letter, path)."""
    changes = []
    for line in output.splitlines():
        if line.strip():
            status, path = line.split("\t", 1)
            changes.append((status[0], path))
    return changes


def problems(spec: TaskSpec, changes: list[tuple[str, str]]) -> list[str]:
    allowed = spec.allowed_paths()
    found = []
    for status, path in changes:
        kind = _KIND.get(status)
        if kind is None:
            found.append(f"{path}: unexpected change type {status!r}")
        elif path not in allowed:
            found.append(f"{path}: not in the task's files ({kind})")
        elif allowed[path] == "test":
            if kind == "delete":
                found.append(f"{path}: an acceptance test file was deleted")
        elif allowed[path] != kind:
            found.append(f"{path}: the task says {allowed[path]}, the change is {kind}")
    return found
