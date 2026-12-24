"""Normalisation per provider shape, pagination, errors, and value dropping (mocked HTTP only)."""
import httpx
import pytest
import respx

from deployiq.connectors.base import AuthError, ProviderError, RealActionsDisabled
from deployiq.connectors.github import GitHubConnector
from deployiq.connectors.render import RenderConnector, normalise_status
from deployiq.connectors.vercel import VercelConnector, normalise_state


@pytest.mark.parametrize("state,current,expected", [
    ("READY", True, "live"), ("READY", False, "superseded"), ("BUILDING", False, "building"),
    ("INITIALIZING", False, "building"), ("QUEUED", False, "queued"), ("ERROR", False, "failed"),
    ("CANCELED", False, "cancelled"), ("SOMETHING_NEW", False, "building"), (None, False, "building"),
])
def test_vercel_states(state, current, expected):
    assert normalise_state(state, current) == expected


@pytest.mark.parametrize("status,expected", [
    ("created", "queued"), ("build_in_progress", "building"), ("update_in_progress", "building"),
    ("pre_deploy_in_progress", "building"), ("live", "live"), ("deactivated", "superseded"),
    ("build_failed", "failed"), ("update_failed", "failed"), ("pre_deploy_failed", "failed"),
    ("canceled", "cancelled"), ("brand_new_status", "building"),
])
def test_render_statuses(status, expected):
    assert normalise_status(status) == expected


def nosleep(_s):
    pass


@respx.mock
def test_vercel_list_and_paginate():
    project = {"id": "prj_1", "name": "web", "link": {"org": "acme", "repo": "shop"},
               "targets": {"production": {"id": "dpl_2", "alias": ["web.example.com"]}}}
    respx.get("https://api.vercel.com/v9/projects").respond(json={"projects": [project]})
    page1 = {"deployments": [{"uid": "dpl_2", "state": "READY", "created": 2000, "ready": 2500, "target": "production",
                              "meta": {"githubCommitSha": "b" * 40, "githubCommitMessage": "two", "githubCommitAuthorName": "A"}}],
             "pagination": {"next": 1999}}
    page2 = {"deployments": [{"uid": "dpl_1", "state": "READY", "created": 1000, "ready": 1500, "target": "production",
                              "meta": {"githubCommitSha": "a" * 40}}], "pagination": {"next": None}}
    route = respx.get("https://api.vercel.com/v6/deployments")
    route.side_effect = [httpx.Response(200, json=page1), httpx.Response(200, json=page2)]
    c = VercelConnector("tok", sleep=nosleep)
    svc = c.list_services()[0]
    deps = c.list_deployments(svc, limit=5)
    assert [d.provider_deployment_id for d in deps] == ["dpl_2", "dpl_1"]
    assert [d.status for d in deps] == ["live", "superseded"]
    assert deps[0].commit_sha == "b" * 40 and deps[0].author == "A"
    assert route.calls[1].request.url.params["until"] == "1999"


@respx.mock
def test_render_env_values_never_leave_connector():
    respx.get("https://api.render.com/v1/services/srv-1/env-vars").respond(json=[
        {"envVar": {"key": "DATABASE_URL", "value": "postgres://u:supersecret@h/db"}, "cursor": "a"},
        {"envVar": {"key": "API_TOKEN", "value": "tok_live_123456789"}, "cursor": "b"}])
    c = RenderConnector("key", "own-1", ["srv-1"], sleep=nosleep)
    from deployiq.connectors.base import NService
    names = c.list_env_var_names(NService(provider="render", provider_service_id="srv-1", name="api"))
    assert names == ["API_TOKEN", "DATABASE_URL"]
    assert "supersecret" not in repr(names) and "tok_live" not in repr(names)


@respx.mock
def test_render_deploys_cursor_pagination_and_normalise():
    def item(i, status):
        return {"deploy": {"id": f"dep-{i}", "status": status, "trigger": "new_commit",
                           "commit": {"id": str(i) * 40, "message": f"m{i}"},
                           "createdAt": "2026-12-24T10:00:00Z", "finishedAt": "2026-12-24T10:01:00Z"}, "cursor": f"dep-{i}"}
    route = respx.get("https://api.render.com/v1/services/srv-1/deploys")
    page1 = [item(1, "live"), item(2, "deactivated")] + [item(i, "deactivated") for i in range(3, 101)]
    route.side_effect = [httpx.Response(200, json=page1), httpx.Response(200, json=[item(101, "weird_status")])]
    c = RenderConnector("key", "own-1", ["srv-1"], sleep=nosleep)
    from deployiq.connectors.base import NService
    deps = c.list_deployments(NService(provider="render", provider_service_id="srv-1", name="api"), limit=101)
    assert [d.status for d in deps[:2]] == ["live", "superseded"]
    assert deps[-1].status == "building" and deps[-1].provider_status == "weird_status"
    assert len(deps) == 101
    assert route.calls[1].request.url.params["cursor"] == "dep-100"


@respx.mock
def test_401_403_raise_clear_errors():
    respx.get("https://api.render.com/v1/services").respond(401, json={"message": "unauthorized"})
    with pytest.raises(AuthError, match="401"):
        RenderConnector("bad", None, sleep=nosleep).list_services()
    respx.get("https://api.vercel.com/v9/projects").respond(403, json={"error": {"message": "forbidden"}})
    with pytest.raises(AuthError, match="403"):
        VercelConnector("bad", sleep=nosleep).list_services()


@respx.mock
def test_429_backs_off_then_succeeds():
    sleeps = []
    route = respx.get("https://api.github.com/repos/acme/shop/commits")
    route.side_effect = [httpx.Response(429, headers={"retry-after": "2"}), httpx.Response(503),
                         httpx.Response(200, json=[{"sha": "a" * 40, "commit": {"message": "x", "author": {"name": "A"}}}])]
    c = GitHubConnector("tok", "acme/shop", sleep=sleeps.append)
    assert c.list_commits(limit=1)[0]["sha"] == "a" * 40
    assert sleeps == [2.0, 1.0]


@respx.mock
def test_persistent_429_gives_up():
    respx.get("https://api.github.com/repos/acme/shop/commits").respond(429)
    with pytest.raises(ProviderError, match="429"):
        GitHubConnector("tok", "acme/shop", sleep=nosleep).list_commits()


@respx.mock
def test_real_write_actions_refused_by_default(monkeypatch):
    from deployiq import config
    monkeypatch.setenv("ALLOW_REAL_ACTIONS", "false")
    config.get_settings.cache_clear()
    from deployiq.connectors.base import NService
    any_call = respx.route().respond(200, json={})
    v = VercelConnector("tok", sleep=nosleep)
    r = RenderConnector("key", "own", sleep=nosleep)
    g = GitHubConnector("tok", "acme/shop", sleep=nosleep)
    svc = NService(provider="render", provider_service_id="srv-1", name="api")
    with pytest.raises(RealActionsDisabled):
        v.rollback(svc, "dpl_1")
    with pytest.raises(RealActionsDisabled):
        r.rollback(svc, "dep-1")
    with pytest.raises(RealActionsDisabled):
        r.set_auto_deploy(svc, False)
    with pytest.raises(RealActionsDisabled):
        g.open_pull_request(branch="b", base="main", files={}, title="t", body="b", commit_message="m")
    assert any_call.call_count == 0
    config.get_settings.cache_clear()


@respx.mock
def test_real_write_allowed_when_enabled(monkeypatch):
    from deployiq import config
    monkeypatch.setenv("ALLOW_REAL_ACTIONS", "true")
    config.get_settings.cache_clear()
    from deployiq.connectors.base import NService
    route = respx.post("https://api.render.com/v1/services/srv-1/rollback").respond(201, json={"id": "dep-9"})
    r = RenderConnector("key", "own", sleep=nosleep)
    r.rollback(NService(provider="render", provider_service_id="srv-1", name="api"), "dep-1")
    assert route.called and route.calls[0].request.content == b'{"deployId":"dep-1"}'
    config.get_settings.cache_clear()


@respx.mock
def test_render_logs_time_window_pagination():
    from deployiq.connectors.base import NDeployment, NService
    from datetime import datetime
    route = respx.get("https://api.render.com/v1/logs")
    route.side_effect = [
        httpx.Response(200, json={"hasMore": True, "nextStartTime": "2026-12-24T10:00:30Z", "nextEndTime": "2026-12-24T10:02:00Z",
                                  "logs": [{"id": "1", "timestamp": "2026-12-24T10:00:10Z", "message": "starting",
                                            "labels": [{"name": "level", "value": "info"}]}]}),
        httpx.Response(200, json={"hasMore": False, "logs": [{"id": "2", "timestamp": "2026-12-24T10:00:40Z",
                                                              "message": "KeyError: 'X'", "labels": [{"name": "level", "value": "error"}]}]}),
    ]
    r = RenderConnector("key", "own-1", sleep=nosleep)
    lines = r.get_logs(NService(provider="render", provider_service_id="srv-1", name="api"),
                       NDeployment(provider="render", provider_service_id="srv-1", provider_deployment_id="dep-1",
                                   status="failed", provider_status="update_failed",
                                   started_at=datetime(2026, 12, 24, 10, 0), finished_at=datetime(2026, 12, 24, 10, 1)))
    assert [l.message for l in lines] == ["starting", "KeyError: 'X'"]
    assert route.calls[0].request.url.params["ownerId"] == "own-1"
    assert route.calls[1].request.url.params["startTime"] == "2026-12-24T10:00:30Z"


@respx.mock
def test_url_check_for_real_mode():
    from deployiq.connectors.sim import UrlCheck
    respx.get("https://shop.example.com/health").mock(side_effect=[httpx.Response(200), httpx.Response(200), httpx.Response(503)])
    res = UrlCheck("https://shop.example.com/health").run(3)
    assert res["passed"] is False and res["summary"] == "2 of 3 requests returned 2xx"
