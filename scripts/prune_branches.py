#!/usr/bin/env python3
"""Classify remote branches and delete only the ones already merged into main.

DRY RUN by default: prints what it would do and touches nothing. Deletion needs
--apply. A branch is deletable only when ALL of these hold:

  * it is not protected (main, staging, every ccr-* session branch, anything in
    --keep), and has no open pull request;
  * it is MERGED, by one of two tests:
      ancestry  its tip is an ancestor of origin/main, or
      content   merging it into origin/main would change nothing (the merge
                result tree equals main's tree), which is how a squash-merged
                or rebased branch shows up: its commits are not ancestors but
                its changes are already on main.

Everything else is reported as UNIQUE (work main does not have) and is never
touched. Usage:

    python3 scripts/prune_branches.py                 # dry run, counts
    python3 scripts/prune_branches.py --list merged   # also list one class
    python3 scripts/prune_branches.py --apply         # delete the merged class
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys

PROTECTED_EXACT = {"main", "master", "staging", "HEAD"}
PROTECTED_PREFIX = ("ccr-",)


def git(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=check)


def remote_branches(remote: str) -> dict[str, str]:
    out = git("ls-remote", "--heads", remote).stdout
    res = {}
    for line in out.splitlines():
        sha, ref = line.split("\t")
        res[ref.removeprefix("refs/heads/")] = sha
    return res


def open_pr_branches(repo: str) -> set[str] | None:
    """Heads of open PRs, via `gh api` REST. None if gh is unavailable."""
    try:
        r = subprocess.run(
            ["gh", "api", "--paginate", f"repos/{repo}/pulls?state=open&per_page=100",
             "--jq", ".[].head.ref"], capture_output=True, text=True, check=True)
    except (OSError, subprocess.CalledProcessError):
        return None
    return {x for x in r.stdout.split() if x}


def is_protected(name: str, keep: set[str]) -> bool:
    return (name in PROTECTED_EXACT or name in keep
            or any(name.startswith(p) for p in PROTECTED_PREFIX))


def classify(sha: str, main_ref: str, main_tree: str) -> str:
    """'ancestry' | 'content' | 'unique'."""
    if git("merge-base", "--is-ancestor", sha, main_ref, check=False).returncode == 0:
        return "ancestry"
    mt = git("merge-tree", "--write-tree", main_ref, sha, check=False)
    first = mt.stdout.splitlines()[0] if mt.stdout else ""
    if mt.returncode == 0 and first == main_tree:
        return "content"
    return "unique"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--remote", default="origin")
    ap.add_argument("--repo", default="aacrit/void--news", help="for the open-PR check")
    ap.add_argument("--apply", action="store_true", help="actually delete the merged class")
    ap.add_argument("--keep", action="append", default=[], help="branch to protect (repeatable)")
    ap.add_argument("--list", choices=["merged", "unique", "protected", "all"], help="list branches in a class")
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    a = ap.parse_args()

    if git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        print("refuse: shallow clone; run `git fetch --unshallow` so ancestry is true", file=sys.stderr)
        return 2
    git("fetch", "--quiet", a.remote)
    main_ref = f"{a.remote}/main"
    main_tree = git("rev-parse", f"{main_ref}^{{tree}}").stdout.strip()
    heads = remote_branches(a.remote)
    open_prs = open_pr_branches(a.repo)
    if open_prs is None:
        print("note: gh unavailable, open-PR check skipped; --apply will refuse", file=sys.stderr)
    keep = set(a.keep)

    classes: dict[str, list[str]] = {"protected": [], "open_pr": [], "merged_ancestry": [],
                                      "merged_content": [], "unique": []}
    for name, sha in sorted(heads.items()):
        if is_protected(name, keep):
            classes["protected"].append(name)
        elif open_prs and name in open_prs:
            classes["open_pr"].append(name)
        else:
            c = classify(sha, main_ref, main_tree)
            classes["unique" if c == "unique" else f"merged_{c}"].append(name)
    merged = classes["merged_ancestry"] + classes["merged_content"]

    if a.json:
        print(json.dumps(classes, indent=1))
    else:
        print(f"remote branches: {len(heads)}  (main = {main_ref})")
        for k in ("protected", "open_pr", "merged_ancestry", "merged_content", "unique"):
            print(f"  {k:16} {len(classes[k])}")
        print(f"  deletable (merged): {len(merged)}")
        want = {"merged": merged, "unique": classes["unique"],
                "protected": classes["protected"] + classes["open_pr"],
                "all": [b for v in classes.values() for b in v]}.get(a.list or "", [])
        for b in want:
            print("   ", b)

    if not a.apply:
        print(f"DRY RUN: would delete {len(merged)} merged branches. Nothing changed. Pass --apply to delete.")
        return 0
    if open_prs is None:
        print("refuse: --apply needs the open-PR check (gh api)", file=sys.stderr)
        return 2
    failed = 0
    for i in range(0, len(merged), 20):
        batch = merged[i:i + 20]
        r = git("push", a.remote, "--delete", *batch, check=False)
        if r.returncode:
            failed += len(batch)
            print(r.stderr, file=sys.stderr)
    print(f"deleted {len(merged) - failed}, failed {failed}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
