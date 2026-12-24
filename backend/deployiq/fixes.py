"""Generates fix patches from the evidence (never from scenario knowledge).

restore_field       the cause commit renamed a response key; add the old key back next to the new one
revert_file_change  the cause commit changed lines in a file; put the previous lines back on top of main
"""
from __future__ import annotations

import difflib
import re

from .connectors.base import SourceConnector


class FixError(Exception):
    pass


def _hunk_segments(patch: str) -> list[tuple[list[str], list[str]]]:
    """Split a unified diff into (removed lines, added lines) change blocks."""
    segs, rem, add = [], [], []
    for line in (patch or "").splitlines():
        if line.startswith("@@") or line.startswith(" ") or line == "":
            if rem or add:
                segs.append((rem, add))
                rem, add = [], []
        elif line.startswith("-") and not line.startswith("---"):
            rem.append(line[1:])
        elif line.startswith("+") and not line.startswith("+++"):
            add.append(line[1:])
    if rem or add:
        segs.append((rem, add))
    return segs


def build_fix(params: dict, source: SourceConnector, base: str = "main") -> dict:
    kind = params.get("kind")
    path = params["file"]
    original = source.read_file(path, base)
    if original is None:
        raise FixError(f"{path} does not exist on {base}")
    if kind == "restore_field":
        old_key, new_key = params["old_key"], params["new_key"]
        if re.search(r"[\"']" + re.escape(old_key) + r"[\"']\s*:", original):
            raise FixError(f"`{old_key}` is already present in {path} on {base}")
        lines = original.splitlines(keepends=True)
        out, done = [], False
        for line in lines:
            out.append(line)
            m = re.match(r"^(\s*)([\"'])" + re.escape(new_key) + r"\2\s*:\s*(.+?)\s*$", line.rstrip("\n"))
            if m and not done:
                indent, quote, value = m.group(1), m.group(2), m.group(3)
                comment = f"  # kept for existing clients; remove once they read {quote}{new_key}{quote}"
                value_part = value if value.endswith(",") else value + ","
                out.append(f"{indent}{quote}{old_key}{quote}: {value_part}{comment}\n")
                done = True
        if not done:
            raise FixError(f"could not find `{new_key}` in {path} on {base}")
        content = "".join(out)
        title = f"Return `{old_key}` alongside `{new_key}` in {path}"
        body = (f"The response field `{old_key}` was renamed to `{new_key}` in {params.get('commit', '')[:7]}. "
                f"Clients that still read `{old_key}` broke. This keeps both names so existing clients keep working.")
    elif kind == "revert_file_change":
        commit = source.get_commit(params["commit"])
        patch = next((f["patch"] for f in commit["files"] or [] if f["filename"] == path), None)
        if not patch:
            raise FixError(f"commit {params['commit'][:7]} does not change {path}")
        content, applied = original, 0
        for removed, added in _hunk_segments(patch):
            if not added:
                continue
            new_block = "\n".join(added) + "\n"
            old_block = ("\n".join(removed) + "\n") if removed else ""
            if content.count(new_block) == 1:
                content = content.replace(new_block, old_block)
                applied += 1
        if not applied:
            raise FixError(f"the change from {params['commit'][:7]} no longer applies cleanly to {path} on {base}")
        title = f"Revert the change to {path} from {params['commit'][:7]}"
        body = (f"Restores the lines in {path} that {params['commit'][:7]} changed. The rest of the file on {base} is "
                f"left as it is.")
    else:
        raise FixError(f"unknown fix kind {kind!r}")
    preview = "".join(difflib.unified_diff(original.splitlines(keepends=True), content.splitlines(keepends=True),
                                           fromfile=f"a/{path}", tofile=f"b/{path}"))
    return {"files": {path: content}, "title": title, "body": body + "\n\nOpened by DeployIQ after approval. Not merged automatically.",
            "commit_message": title, "preview": preview}
