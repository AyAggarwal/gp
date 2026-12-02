"""The git the coder needs: a worktree per attempt, what changed, a commit, landing on main. Trusted code, run on
the host (never by the model)."""

from __future__ import annotations

import subprocess
from pathlib import Path


class GitError(Exception):
    pass


def git(repo: Path, *args: str, check: bool = True) -> str:
    done = subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=300)
    if check and done.returncode != 0:
        raise GitError(f"git {' '.join(args)}: {done.stderr.strip() or done.stdout.strip()}")
    return done.stdout


def branch_name(task_id: int) -> str:
    return f"task/{task_id}"


def worktree(repo: Path, worktrees: Path, task_id: int, attempt: str) -> Path:
    """A fresh worktree of main on the task's branch (reset if the branch exists from an earlier attempt)."""
    path = worktrees / f"task-{task_id}-{attempt}"
    if path.exists():
        return path  # a recovered workflow resumes in the worktree it made
    worktrees.mkdir(parents=True, exist_ok=True)
    if git(repo, "remote", check=False).strip():  # start from the newest main, whoever landed it
        git(repo, "pull", "-q", "--ff-only", "origin", "main")
    git(repo, "worktree", "add", "-B", branch_name(task_id), str(path), "main")
    return path


def fork_point(checkout: Path) -> str:
    """Where the task branched from main: changes are measured from here, so main moving on is not the task's."""
    return git(checkout, "merge-base", "main", "HEAD").strip()


def changes(checkout: Path) -> str:
    """Every change the task made since it branched, staged and new files included, as `--name-status` lines."""
    git(checkout, "add", "-A")
    return git(checkout, "diff", "--cached", "--name-status", "--no-renames", fork_point(checkout))


def commit(checkout: Path, message: str) -> str:
    git(checkout, "add", "-A")
    git(checkout, "-c", "user.name=gpai coder", "-c", "user.email=coder@gpai.local", "commit", "-qm", message)
    return git(checkout, "rev-parse", "HEAD").strip()


def diff_stat(checkout: Path) -> str:
    return git(checkout, "diff", "--stat", "main...HEAD")


def land(repo: Path, task_id: int, *, push: bool) -> str:
    """Put the task's branch on main: fast-forward, or rebase onto main first. Returns main's new commit."""
    branch = branch_name(task_id)
    if not _is_ancestor(repo, branch):  # main moved since the task branched: replay the task on top
        try:
            git(repo, "rebase", "main", branch)
        except GitError:
            git(repo, "rebase", "--abort", check=False)
            git(repo, "checkout", "-q", "main")
            raise
        git(repo, "checkout", "-q", "main")
    git(repo, "merge", "--ff-only", branch)
    if push:
        git(repo, "push", "origin", "main")
    return git(repo, "rev-parse", "main").strip()


def _is_ancestor(repo: Path, branch: str) -> bool:
    return subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", "main", branch]).returncode == 0


def remove_worktree(repo: Path, path: Path) -> None:
    git(repo, "worktree", "remove", "--force", str(path), check=False)
