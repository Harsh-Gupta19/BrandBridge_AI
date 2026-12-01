"""Pre-flight helper: every git worktree of this repository, and a warning for each other worktree
that has uncommitted changes or a running Python process working inside it.

    python worktrees.py REPO [--paths P ...]

Prints one line per worktree ("worktree <path> [<branch>] <HEAD7>: clean" or the warnings) and
always exits 0: the idle run only warns (see hpc/t5/WORKING_RULES.md). ``--paths`` checks these
folders instead of the worktree list (tests). Read-only: git status and the process table.
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys


def worktrees(repo: str) -> list[dict[str, str]]:
    out = subprocess.run(["git", "-C", repo, "worktree", "list", "--porcelain"],
                         capture_output=True, text=True, check=True).stdout
    items, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                items.append(cur)
            cur = {}
            continue
        key, _, value = line.partition(" ")
        cur[key] = value
    return items


def norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(path)))


def pythons_inside(path: str) -> list[str]:
    import psutil

    root = norm(path)
    me = psutil.Process()
    skip = {me.pid} | {p.pid for p in me.parents()}  # this check and its launcher
    found = []
    for p in psutil.process_iter(["name", "pid"]):
        if p.info["pid"] in skip or not (p.info.get("name") or "").lower().startswith("python"):
            continue
        try:
            cwd = norm(p.cwd())
        except (psutil.Error, OSError):
            continue
        if cwd == root or cwd.startswith(root + os.sep):
            found.append(f"pid {p.info['pid']}")
    return found


def main() -> int:
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("repo")
    a.add_argument("--paths", nargs="*")
    args = a.parse_args()
    me = norm(args.repo)
    if args.paths is not None:
        items = [{"worktree": p, "branch": "(given)", "HEAD": ""} for p in args.paths]
    else:
        items = worktrees(args.repo)
    for wt in items:
        path = wt["worktree"]
        branch = wt.get("branch", "(detached)").removeprefix("refs/heads/")
        head = wt.get("HEAD", "")[:7]
        if norm(path) == me:
            print(f"worktree {path} [{branch}] {head}: this folder")
            continue
        notes = []
        status = subprocess.run(["git", "-C", path, "status", "--porcelain"],
                                capture_output=True, text=True)
        changed = [x for x in status.stdout.splitlines() if x.strip()]
        if status.returncode != 0:
            notes.append("WARNING git status failed")
        elif changed:
            notes.append(f"WARNING {len(changed)} uncommitted changes")
        procs = pythons_inside(path)
        if procs:
            notes.append(f"WARNING python running inside ({', '.join(procs)})")
        print(f"worktree {path} [{branch}] {head}: {'; '.join(notes) or 'clean'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
