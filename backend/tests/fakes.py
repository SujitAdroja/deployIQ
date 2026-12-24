"""In-memory provider and source connectors for unit tests."""
from __future__ import annotations

from datetime import datetime, timedelta

from deployiq.connectors.base import LogLine, NDeployment, NService, ProviderConnector, SourceConnector
from deployiq.connectors.registry import Registry



def t0() -> datetime:
    """Reference time, computed per call so slow test runs never age the fixtures."""
    return datetime.utcnow() - timedelta(minutes=15)


class FakeProvider(ProviderConnector):
    def __init__(self, provider="render", mode="sim"):
        self.provider = provider
        self.mode = mode
        self.services: list[NService] = []
        self.deployments: dict[str, list[NDeployment]] = {}
        self.logs: dict[str, list[str]] = {}
        self.env: dict[str, dict[str, str]] = {}
        self.calls: list[tuple] = []

    def health(self):
        return {"ok": True}

    def list_services(self):
        return list(self.services)

    def list_deployments(self, service, limit=20):
        return list(self.deployments.get(service.provider_service_id, []))[:limit]

    def get_logs(self, service, deployment):
        return [LogLine(ts=None, level="info", stream="app", message=m) for m in self.logs.get(deployment.provider_deployment_id, [])]

    def list_env_var_names(self, service):
        return sorted(self.env.get(service.provider_service_id, {}))

    def rollback(self, service, target_deployment_id):
        self.guard_write("roll back")
        self.calls.append(("rollback", service.provider_service_id, target_deployment_id))
        return {"requested": True}

    def set_auto_deploy(self, service, enabled):
        self.guard_write("auto-deploy")
        self.calls.append(("auto_deploy", service.provider_service_id, enabled))
        return {"supported": True}


class FakeSource(SourceConnector):
    def __init__(self, mode="sim"):
        self.mode = mode
        self.repo = "acme/shop"
        self.commits: dict[str, dict] = {}
        self.files: dict[tuple[str, str], str] = {}
        self.order: list[str] = []

    def add_commit(self, sha, message, files, author="Dev One", parent=None):
        self.commits[sha] = {"sha": sha, "message": message, "author": author, "date": None,
                             "parents": [parent] if parent else [], "files": files}
        self.order.append(sha)

    def health(self):
        return {"ok": True}

    def list_commits(self, ref="main", limit=30):
        return [self.commits[s] for s in reversed(self.order)][:limit]

    def get_commit(self, sha):
        for k, v in self.commits.items():
            if k.startswith(sha):
                return v
        raise KeyError(sha)

    def compare(self, base, head):
        i, j = self.order.index(base), self.order.index(head)
        commits = [self.commits[s] for s in self.order[i + 1: j + 1]]
        return {"status": "ahead", "commits": commits, "files": [f for c in commits for f in c["files"]]}

    def read_file(self, path, ref):
        return self.files.get((path, ref))

    def open_pull_request(self, **kw):
        self.guard_write("open a pull request")
        return {"number": 1, "head_sha": "f" * 40, "files": []}

    def get_check_runs(self, ref):
        return []


def dep(provider, service_id, dep_id, status, commit, message, minutes, provider_status=None):
    start = t0() + timedelta(minutes=minutes)
    return NDeployment(provider=provider, provider_service_id=service_id, provider_deployment_id=dep_id, status=status,
                       provider_status=provider_status or status, commit_sha=commit, commit_message=message,
                       author="Dev One", created_at=start, started_at=start,
                       finished_at=start + timedelta(seconds=20) if status != "building" else None)


def blocked_release_world(log_lines: list[str]) -> tuple[Registry, FakeProvider, FakeSource]:
    """A Render-style API whose latest deploy failed at startup (missing variable)."""
    render = FakeProvider("render")
    render.services = [NService(provider="render", provider_service_id="srv-api", name="shop-api",
                                url="http://127.0.0.1:9102", root_dir="api", auto_deploy=True)]
    good, bad = "a" * 40, "b" * 40
    render.deployments["srv-api"] = [
        dep("render", "srv-api", "dep-bad", "failed", bad, "Read tax service location from environment", 10, "update_failed"),
        dep("render", "srv-api", "dep-good", "live", good, "Add trail map set to catalog", 0, "live"),
    ]
    render.logs["dep-bad"] = log_lines
    render.env["srv-api"] = {"DATABASE_URL": "postgres://shop:hunter2@db:5432/shop", "LOG_LEVEL": "info",
                             "PAYMENTS_SECRET_KEY": "sk_test_abcdefghijkl123456"}
    vercel = FakeProvider("vercel")
    vercel.services = [NService(provider="vercel", provider_service_id="prj_web", name="shop-web",
                                url="http://127.0.0.1:9101", root_dir="web")]
    vercel.deployments["prj_web"] = [dep("vercel", "prj_web", "dpl_web1", "live", "c" * 40, "Update footer copy", 8, "READY")]
    src = FakeSource()
    src.add_commit(good, "Add trail map set to catalog", [{"filename": "api/catalog.py", "status": "modified",
                                                            "patch": "@@ -1 +1,2 @@\n PRODUCTS = [\n+    {\"id\": \"map\"},"}])
    src.add_commit("c" * 40, "Update footer copy", [{"filename": "web/index.html", "status": "modified",
                                                    "patch": "@@ -1 +1 @@\n-<footer>a</footer>\n+<footer>b</footer>"}], parent=good)
    src.add_commit(bad, "Read tax service location from environment", [{
        "filename": "api/app.py", "status": "modified",
        "patch": "@@ -20,3 +20,6 @@\n SHIPPING\n+# Regional tax rates are looked up from the tax service.\n"
                 "+TAX_SERVICE_URL = os.environ[\"TAX_SERVICE_URL\"]\n+\n"}], parent="c" * 40)
    reg = Registry(providers={"render": render, "vercel": vercel}, source=src)
    return reg, render, src


FAILED_LOG = [
    "==> Running 'uvicorn app:app --port 9203'",
    "Traceback (most recent call last):",
    '  File "/srv/api/app.py", line 19, in <module>',
    '    TAX_SERVICE_URL = os.environ["TAX_SERVICE_URL"]',
    "KeyError: 'TAX_SERVICE_URL'",
    "==> Exited with status 1",
]
