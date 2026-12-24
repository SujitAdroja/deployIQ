"""GitHub REST API connector for commits, diffs, files, branches and pull requests."""
from __future__ import annotations

import base64
import re

from .base import ProviderError, SourceConnector
from .http import ProviderHTTP

LINK_NEXT = re.compile(r'<([^>]+)>;\s*rel="next"')


def _commit(c: dict) -> dict:
    commit = c.get("commit") or {}
    author = commit.get("author") or {}
    return {
        "sha": c["sha"], "message": commit.get("message", ""), "author": author.get("name"),
        "date": author.get("date"), "parents": [p["sha"] for p in c.get("parents", [])],
        "files": [{"filename": f["filename"], "status": f.get("status"), "patch": f.get("patch", ""),
                   "additions": f.get("additions", 0), "deletions": f.get("deletions", 0)}
                  for f in c.get("files", [])] if "files" in c else None,
    }


class GitHubConnector(SourceConnector):
    provider = "github"

    def __init__(self, token: str, repo: str, base_url: str = "https://api.github.com", mode: str = "real",
                 transport=None, sleep=None):
        self.mode = mode
        self.repo = repo
        kw = {"transport": transport}
        if sleep:
            kw["sleep"] = sleep
        self.http = ProviderHTTP("github", base_url, {
            "Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28"}, **kw)

    def health(self) -> dict:
        self.http.get(f"/repos/{self.repo}/commits", params={"per_page": 1})
        return {"ok": True}

    def list_commits(self, ref: str = "main", limit: int = 30) -> list[dict]:
        out, page = [], 1
        while len(out) < limit:
            res = self.http.get(f"/repos/{self.repo}/commits", params={"sha": ref, "per_page": min(100, limit), "page": page})
            out += [_commit(c) for c in res.json()]
            if not LINK_NEXT.search(res.headers.get("link", "")):
                break
            page += 1
        return out[:limit]

    def get_commit(self, sha: str) -> dict:
        return _commit(self.http.get(f"/repos/{self.repo}/commits/{sha}").json())

    def compare(self, base: str, head: str) -> dict:
        data = self.http.get(f"/repos/{self.repo}/compare/{base}...{head}").json()
        return {"status": data.get("status"), "commits": [_commit(c) for c in data.get("commits", [])],
                "files": [{"filename": f["filename"], "status": f.get("status"), "patch": f.get("patch", "")}
                          for f in data.get("files", [])]}

    def read_file(self, path: str, ref: str) -> str | None:
        try:
            data = self.http.get(f"/repos/{self.repo}/contents/{path}", params={"ref": ref}).json()
        except ProviderError as exc:
            if exc.status == 404:
                return None
            raise
        if data.get("encoding") == "base64":
            return base64.b64decode(data["content"]).decode(errors="replace")
        return data.get("content")

    def open_pull_request(self, *, branch: str, base: str, files: dict[str, str], title: str, body: str,
                          commit_message: str) -> dict:
        self.guard_write("open a GitHub pull request")
        base_sha = self.http.get(f"/repos/{self.repo}/git/ref/heads/{base}").json()["object"]["sha"]
        self.http.request("POST", f"/repos/{self.repo}/git/refs", json={"ref": f"refs/heads/{branch}", "sha": base_sha})
        head_sha = base_sha
        for path, content in files.items():
            current = self.http.get(f"/repos/{self.repo}/contents/{path}", params={"ref": branch}).json()
            res = self.http.request("PUT", f"/repos/{self.repo}/contents/{path}", json={
                "message": commit_message, "branch": branch, "sha": current.get("sha"),
                "content": base64.b64encode(content.encode()).decode()})
            head_sha = res.json()["commit"]["sha"]
        pr = self.http.request("POST", f"/repos/{self.repo}/pulls",
                               json={"title": title, "head": branch, "base": base, "body": body}).json()
        files_res = self.http.get(f"/repos/{self.repo}/pulls/{pr['number']}/files").json()
        return {"number": pr["number"], "url": pr.get("html_url"), "branch": branch, "base_sha": base_sha,
                "head_sha": head_sha, "files": [{"filename": f["filename"], "patch": f.get("patch", "")} for f in files_res]}

    def get_check_runs(self, ref: str) -> list[dict]:
        data = self.http.get(f"/repos/{self.repo}/commits/{ref}/check-runs").json()
        return [{"name": r.get("name"), "status": r.get("status"), "conclusion": r.get("conclusion"),
                 "summary": (r.get("output") or {}).get("summary"), "text": (r.get("output") or {}).get("text")}
                for r in data.get("check_runs", [])]
