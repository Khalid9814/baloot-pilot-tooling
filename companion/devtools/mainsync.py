#!/usr/bin/env python3
"""Create a trailer-bearing main merge, or audit branch commit metadata."""

from __future__ import annotations

import argparse
import json
import re
import os
import subprocess
import sys
import tempfile
from pathlib import Path


IDENTITY = ("Baloot Autopilot (Codex)", "200409231+Khalid9814@users.noreply.github.com")
TRAILERS = "Co-Authored-By: Codex <noreply@openai.com>\nAuthored-by-agent: Codex"
CLAUDE_IDENTITY = ("Claude", "noreply@anthropic.com")
CLAUDE_COAUTHOR = re.compile(r"Co-Authored-By: Claude [A-Za-z0-9 .]+ <noreply@anthropic\.com>")
CLAUDE_SESSION = re.compile(r"Claude-Session: https://claude\.ai/code/session_[A-Za-z0-9]+")


class SyncError(RuntimeError):
    """An operation cannot be proved safe or complete."""


def git(repo: Path, *args: str, input: str | None = None,
        allowed: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess:
    result = subprocess.run(
        ["git", "--no-replace-objects", "-C", str(repo), *args],
        input=input, text=True, capture_output=True,
        env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"}, check=False,
    )
    if result.returncode not in allowed:
        raise SyncError(f"git {args[0]} exit {result.returncode}: "
                        f"{result.stderr.strip() or result.stdout.strip()}")
    return result


def commit_id(repo: Path, ref: str) -> str:
    return git(repo, "rev-parse", "--verify", "--end-of-options", f"{ref}^{{commit}}").stdout.strip()


def configured_identity(repo: Path) -> tuple[str, str]:
    identity = tuple(git(repo, "config", "--get", key).stdout.strip()
                     for key in ("user.name", "user.email"))
    if identity != IDENTITY:
        raise SyncError("configured identity must be Baloot Autopilot (Codex) with the owner-approved email")
    return identity


def repository(worktree: Path) -> Path:
    repo = worktree.expanduser().resolve()
    top = Path(git(repo, "rev-parse", "--show-toplevel").stdout.strip()).resolve()
    if top != repo:
        raise SyncError(f"provide the exact worktree root: {top}")
    if git(repo, "rev-parse", "--is-shallow-repository").stdout.strip() != "false":
        raise SyncError("shallow history cannot prove every branch commit")
    return repo


GITHUB_COMMITTER = ("GitHub", "noreply@github.com")
GRANDFATHERED_PATH = Path(__file__).resolve().parent / "trailer-grandfathered.json"


def grandfathered(sha: str) -> bool:
    # Claude 2026-11-04: exact-SHA ledger for commits published before C18; each entry is audited.
    try:
        entry = json.loads(GRANDFATHERED_PATH.read_text()).get(sha)
    except FileNotFoundError:
        return False
    return isinstance(entry, dict) and all(entry.get(k) for k in ("reason", "adjudicated_by", "adjudicated_at"))
GITHUB_UPDATE_BRANCH_MESSAGE = re.compile(r"Merge branch 'main' into [^\n]+\n?")


def github_update_branch_merge(repo: Path, sha: str, message: str) -> bool:
    if not GITHUB_UPDATE_BRANCH_MESSAGE.fullmatch(message.rstrip("\n") + "\n"):
        return False
    parents = git(repo, "rev-list", "--parents", "-n", "1", sha).stdout.split()[1:]
    if len(parents) != 2:
        return False
    if git(repo, "merge-base", "--is-ancestor", parents[1], "origin/main", allowed=(0, 1)).returncode != 0:
        return False
    merged = git(repo, "merge-tree", "--write-tree", parents[0], parents[1], allowed=(0, 1))
    if merged.returncode != 0:
        return False
    tree = git(repo, "rev-parse", "--verify", "--end-of-options", f"{sha}^{{tree}}").stdout.strip()
    return merged.stdout.split("\n", 1)[0].strip() == tree


def commit_problems(repo: Path, sha: str, identity: tuple[str, str]) -> list[str]:
    fields = git(repo, "show", "-s", "--format=%an%x00%ae%x00%cn%x00%ce%x00%B", sha).stdout.split("\0", 4)
    if len(fields) != 5:
        raise SyncError(f"unreadable commit metadata: {sha}")
    author_name, author_email, committer_name, committer_email, message = fields
    problems = []
    if (author_name, author_email) == CLAUDE_IDENTITY and (committer_name, committer_email) == CLAUDE_IDENTITY:
        # Published Claude-authored part of a mixed-authorship PR (governance: per-part authorship).
        final = message.rstrip("\n").rsplit("\n\n", 1)[-1].splitlines()
        if len(final) != 2 or not CLAUDE_COAUTHOR.fullmatch(final[0]) or not CLAUDE_SESSION.fullmatch(final[1]):
            problems.append("Claude-authored commit: final paragraph must be exactly the Claude Co-Authored-By and Claude-Session lines")
        return problems
    if (author_name, author_email) == identity and grandfathered(sha):
        return problems
    if (committer_name, committer_email) == GITHUB_COMMITTER and github_update_branch_merge(repo, sha, message):
        # Claude 2026-11-04: GitHub "update branch" merge (no agent authored content). Accepted only when it is
        # proved a pure, conflict-free merge of origin/main history: 2 parents, 2nd parent reachable from
        # origin/main, and the committed tree equals `git merge-tree --write-tree p1 p2` (no manual resolution).
        return problems
    if (author_name, author_email) != identity or (committer_name, committer_email) != identity:
        problems.append("author/committer identity differs from configured identity")
    if not message.rstrip("\n").endswith("\n\n" + TRAILERS):
        problems.append("final paragraph must be exactly the two required Codex trailer lines")
    return problems


def audit(worktree: Path, head: str = "HEAD") -> int:
    repo = repository(worktree)
    identity = configured_identity(repo)
    base, tip = commit_id(repo, "origin/main"), commit_id(repo, head)
    commits = git(repo, "rev-list", f"{base}..{tip}").stdout.splitlines()
    failures = 0
    for sha in commits:
        problems = commit_problems(repo, sha, identity)
        if problems:
            failures += 1
            print(f"FAIL commit-trailers: {sha}: {'; '.join(problems)}", flush=True)
    if failures:
        print(f"FAIL commit-trailers: {failures}/{len(commits)} commits; origin/main {base} .. {tip}")
        return 1
    print(f"PASS commit-trailers: {len(commits)} commits; origin/main {base} .. {tip} (merges included)")
    return 0


def trailer_cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit every origin/main..HEAD commit, including merges.")
    parser.add_argument("worktree", type=Path)
    parser.add_argument("--head", default="HEAD", help="read-only audit of an exact historical commit")
    args = parser.parse_args(argv)
    try:
        return audit(args.worktree, args.head)
    except (SyncError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"FAIL commit-trailers: {exc}", file=sys.stderr)
        return 1


def gate_commands(repo: Path, base: str) -> list[list[str]]:
    """Mandatory commit audit plus the gate's existing three whitespace checks."""
    return [
        [sys.executable, str(Path(__file__).with_name("gate.py")), "commit-trailers", str(repo)],
        ["git", "diff", "--check", f"{base}...HEAD"],
        ["git", "diff", "--check"],
        ["git", "diff", "--cached", "--check"],
    ]


def clean_worktree(repo: Path) -> None:
    if git(repo, "status", "--porcelain=v1", "--untracked-files=all", "--ignore-submodules=none").stdout:
        raise SyncError("dirty worktree; commit or otherwise handle your changes before syncing")
    for name in ("MERGE_HEAD", "CHERRY_PICK_HEAD", "REVERT_HEAD", "rebase-merge", "rebase-apply", "sequencer"):
        state = Path(git(repo, "rev-parse", "--git-path", name).stdout.strip())
        if (repo / state).exists():
            raise SyncError(f"operation already in progress: {name}")


def snapshot(repo: Path, label: str, base: str, head: str) -> None:
    parents = git(repo, "show", "-s", "--format=%P", head).stdout.strip()
    tree = git(repo, "rev-parse", f"{head}^{{tree}}").stdout.strip()
    diff = git(repo, "diff", "--binary", "--no-ext-diff", "--no-textconv", base, head, "--").stdout
    patch = git(repo, "patch-id", "--stable", input=diff).stdout.split()
    print(f"{label} head={head} main={base}")
    print(f"{label} parents={parents or '(root)'}")
    print(f"{label} tree={tree}")
    print(f"{label} patch-id={patch[0] if patch else '(empty)'}", flush=True)


def sync(worktree: Path) -> int:
    repo = repository(worktree)
    clean_worktree(repo)
    branch = git(repo, "symbolic-ref", "--short", "HEAD").stdout.strip()
    head = commit_id(repo, "HEAD")
    identity = configured_identity(repo)
    expected_ident = f"{identity[0]} <{identity[1]}> "
    for role in ("GIT_AUTHOR_IDENT", "GIT_COMMITTER_IDENT"):
        if not git(repo, "var", role).stdout.startswith(expected_ident):
            raise SyncError(f"effective {role} identity differs from configured identity")

    git(repo, "fetch", "origin", "main")
    main = commit_id(repo, "origin/main")
    if commit_id(repo, "FETCH_HEAD") != main:
        raise SyncError("origin/main does not match fetched main; check the origin fetch mapping")
    contains = git(repo, "merge-base", "--is-ancestor", main, head, allowed=(0, 1))
    if contains.returncode == 0:
        raise SyncError("HEAD already contains origin/main; no merge created")
    bases = git(repo, "merge-base", "--all", head, main).stdout.splitlines()
    if len(bases) != 1:
        raise SyncError("main sync requires one unambiguous old main merge base")
    old_main = bases[0]
    snapshot(repo, "BEFORE", old_main, head)
    predicted = git(repo, "merge-tree", "--write-tree", "HEAD", "origin/main", allowed=(0, 1))
    if predicted.returncode == 1:
        raise SyncError(f"merge-tree conflict; no merge attempted:\n{predicted.stdout}{predicted.stderr}")
    tree = predicted.stdout.strip()
    if git(repo, "cat-file", "-t", tree).stdout.strip() != "tree":
        raise SyncError("merge-tree did not produce one tree object")
    clean_worktree(repo)
    if commit_id(repo, "HEAD") != head or commit_id(repo, "origin/main") != main:
        raise SyncError("HEAD or origin/main changed during preflight")

    message = f"Merge origin/main into {branch}\n\nMain sync: {old_main} -> {main}\n\n{TRAILERS}\n"
    with tempfile.TemporaryDirectory(prefix="codex-mainsync-") as temporary:
        msgfile = Path(temporary) / "message.txt"
        msgfile.write_text(message, encoding="utf-8")
        merged = git(repo, "merge", "--no-ff", "-F", str(msgfile), "origin/main")
        print(merged.stdout, end="", flush=True)
    after = commit_id(repo, "HEAD")
    snapshot(repo, "AFTER", main, after)
    actual_tree = git(repo, "rev-parse", "HEAD^{tree}").stdout.strip()
    if actual_tree != tree:
        raise SyncError(f"committed tree {actual_tree} != merge-tree {tree}; retain state for inspection")
    parents = git(repo, "show", "-s", "--format=%P", after).stdout.strip()
    if parents != f"{head} {main}":
        raise SyncError(f"unexpected merge parents: {parents}; retain state for inspection")
    problems = commit_problems(repo, after, identity)
    if problems:
        raise SyncError(f"created merge metadata invalid: {'; '.join(problems)}; retain state for inspection")
    clean_worktree(repo)
    print(f"PASS merge-tree: committed tree == {tree}; parents and trailers verified", flush=True)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("worktree", type=Path)
    args = parser.parse_args(argv)
    try:
        return sync(args.worktree)
    except (SyncError, OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"STOP mainsync: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
