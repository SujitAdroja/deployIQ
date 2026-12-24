"""Thin wrappers around the git CLI for the local sample repo."""
from __future__ import annotations

import os
import subprocess
import threading
from pathlib import Path

from .config import REPO

SEP = "\x1f"
REC = "\x1e"
BOT_AUTHOR = ("DeployIQ", "deployiq@localhost")
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


# Serialises commands that write to the shared .git directory.
WRITE_LOCK = threading.RLock()


class GitError(RuntimeError):
    pass


def git(*args: str, cwd: Path | None = None, env: dict | None = None, check: bool = True) -> str:
    full_env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", **(env or {})}
    proc = subprocess.run(["git", *args], cwd=cwd or REPO, env=full_env, capture_output=True, text=True)
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def author_env(name: str, email: str, date: str | None = None) -> dict:
    env = {
        "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
        "GIT_COMMITTER_NAME": name, "GIT_COMMITTER_EMAIL": email,
    }
    if date:
        env["GIT_AUTHOR_DATE"] = date
        env["GIT_COMMITTER_DATE"] = date
    return env


def rev_parse(ref: str) -> str | None:
    out = git("rev-parse", "--verify", "--quiet", ref + "^{commit}", check=False).strip()
    return out or None


def blob_sha(ref: str, path: str) -> str | None:
    out = git("rev-parse", "--verify", "--quiet", f"{ref}:{path}", check=False).strip()
    return out or None


LOG_FORMAT = SEP.join(["%H", "%P", "%an", "%ae", "%aI", "%cn", "%ce", "%cI", "%B"]) + REC


def _parse_log(out: str) -> list[dict]:
    commits = []
    for rec in out.split(REC):
        rec = rec.strip("\n")
        if not rec:
            continue
        parts = rec.split(SEP)
        if len(parts) < 9:
            continue
        sha, parents, an, ae, ad, cn, ce, cd, body = parts[:9]
        commits.append({
            "sha": sha, "parents": parents.split() if parents else [],
            "author": {"name": an, "email": ae, "date": ad},
            "committer": {"name": cn, "email": ce, "date": cd},
            "message": body.strip(),
        })
    return commits


def log(ref: str = "main", max_count: int = 30, skip: int = 0, path: str | None = None) -> list[dict]:
    args = ["log", f"--format={LOG_FORMAT}", f"--max-count={max_count}", f"--skip={skip}", ref]
    if path:
        args += ["--", path]
    return _parse_log(git(*args))


def commit_info(ref: str) -> dict | None:
    sha = rev_parse(ref)
    if not sha:
        return None
    return _parse_log(git("log", "-1", f"--format={LOG_FORMAT}", sha))[0]


def _split_patch(patch_text: str) -> dict[str, str]:
    """Split `git diff -p` output into {path: patch from the first hunk}."""
    files: dict[str, str] = {}
    current = None
    buf: list[str] = []
    for line in patch_text.splitlines():
        if line.startswith("diff --git "):
            if current is not None:
                files[current] = "\n".join(buf)
            current = line.split(" b/", 1)[-1]
            buf = []
            continue
        if current is None:
            continue
        if buf or line.startswith("@@"):
            buf.append(line)
    if current is not None:
        files[current] = "\n".join(buf)
    return files


STATUS_NAMES = {"A": "added", "M": "modified", "D": "removed", "R": "renamed"}


def diff_files(base: str | None, head: str) -> list[dict]:
    """GitHub-style file list with patches between base and head (base None = root commit)."""
    if base is None:
        range_args = [EMPTY_TREE, head]
    else:
        range_args = [base, head]
    names = git("diff", "--name-status", "-M", *range_args)
    stats = git("diff", "--numstat", "-M", *range_args)
    patches = _split_patch(git("diff", "-p", "-M", "--unified=3", *range_args))
    add_del = {}
    for line in stats.splitlines():
        a, d, path = line.split("\t", 2)
        if " => " in path:
            path = path.split(" => ")[-1].strip("{}")
        add_del[path] = (int(a) if a.isdigit() else 0, int(d) if d.isdigit() else 0)
    files = []
    for line in names.splitlines():
        parts = line.split("\t")
        code = parts[0][0]
        path = parts[-1]
        a, d = add_del.get(path, (0, 0))
        entry = {
            "filename": path, "status": STATUS_NAMES.get(code, "modified"),
            "additions": a, "deletions": d, "changes": a + d,
            "patch": patches.get(path, ""),
        }
        if code == "R":
            entry["previous_filename"] = parts[1]
        files.append(entry)
    return files


def commit_files(sha: str) -> list[dict]:
    info = commit_info(sha)
    parent = info["parents"][0] if info and info["parents"] else None
    return diff_files(parent, sha)


def file_at(ref: str, path: str) -> str | None:
    proc = subprocess.run(["git", "show", f"{ref}:{path}"], cwd=REPO, capture_output=True, text=True)
    return proc.stdout if proc.returncode == 0 else None


def changed_paths(base: str, head: str) -> list[str]:
    return [p for p in git("diff", "--name-only", base, head).splitlines() if p]


def last_commit_touching(base: str | None, head: str, path: str) -> str | None:
    rng = f"{base}..{head}" if base else head
    out = git("log", "-1", "--format=%H", rng, "--", path).strip()
    return out or None


def worktree_add(path: Path, ref: str, branch: str | None = None) -> None:
    with WRITE_LOCK:
        if branch:
            git("worktree", "add", str(path), branch)
        else:
            git("worktree", "add", "--detach", str(path), ref)


def worktree_remove(path: Path) -> None:
    with WRITE_LOCK:
        git("worktree", "remove", "--force", str(path), check=False)


def commit_all(cwd: Path, message: str, author: tuple[str, str], date: str | None = None) -> str:
    env = author_env(author[0], author[1], date)
    with WRITE_LOCK:
        git("add", "-A", cwd=cwd)
        git("commit", "-q", "-m", message, cwd=cwd, env=env)
    return git("rev-parse", "HEAD", cwd=cwd).strip()
