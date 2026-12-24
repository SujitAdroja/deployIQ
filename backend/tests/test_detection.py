"""Fingerprinting, duplicate prevention, ingestion idempotency."""
from sqlalchemy import func, select

from deployiq.detection import fingerprint, ingest_browser_error, parse_frames


def chrome_error(line=45, col=60, msg="Cannot read properties of undefined (reading 'toFixed')"):
    return {"message": msg, "stack": f"TypeError: {msg}\n    at renderOrder (http://127.0.0.1:9101/app.js:{line}:{col})\n"
                                     f"    at checkout (http://127.0.0.1:9101/app.js:64:3)",
            "page": "/", "release": "a" * 40, "service": "shop-web", "traffic": "generated",
            "recent_calls": [{"method": "POST", "path": "/checkout", "status": 200, "host": "127.0.0.1:9102"}]}


def test_parse_chrome_and_firefox_frames():
    f = parse_frames("TypeError: x\n    at renderOrder (http://127.0.0.1:9101/app.js:45:60)")[0]
    assert (f["function"], f["path"], f["line"], f["col"], f["host"]) == ("renderOrder", "/app.js", 45, 60, "127.0.0.1:9101")
    f = parse_frames("renderOrder@http://127.0.0.1:9101/app.js:45:60")[0]
    assert f["function"] == "renderOrder" and f["line"] == 45
    f = parse_frames("    at http://127.0.0.1:9101/app.js:3:1")[0]
    assert f["function"] == "<anonymous>"


def test_fingerprint_ignores_line_numbers_but_not_message():
    a = parse_frames(chrome_error(45)["stack"])[0]
    b = parse_frames(chrome_error(52, 9)["stack"])[0]
    assert fingerprint("shop-web", "x 12", a) == fingerprint("shop-web", "x 99", b)
    assert fingerprint("shop-web", "reading 'toFixed'", a) != fingerprint("shop-web", "reading 'length'", a)
    assert fingerprint("shop-web", "m", a) != fingerprint("shop-api", "m", a)


def test_burst_opens_exactly_one_incident(world):
    from deployiq.db import session_scope
    from deployiq.models import ErrorEvent, Incident, Investigation, ServiceLink
    results = [ingest_browser_error(chrome_error(45 + i % 2)) for i in range(7)]
    assert [r["opened"] for r in results].count(True) == 1
    assert results[0]["incident_id"] is None and results[1]["incident_id"] is None
    assert results[2]["opened"] and all(r["incident_id"] == results[2]["incident_id"] for r in results[2:])
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Incident).where(Incident.kind == "browser_errors")) == 1
        assert db.scalar(select(func.count()).select_from(ErrorEvent)) == 7
        inc = db.scalar(select(Incident).where(Incident.kind == "browser_errors"))
        assert inc.error_count == 7
        assert db.scalar(select(func.count()).select_from(Investigation).where(Investigation.incident_id == inc.id)) == 1
        link = db.scalar(select(ServiceLink).where(ServiceLink.source_service_id == "shop-web"))
        assert link.target_service_id == "shop-api"


def test_below_threshold_opens_nothing(world):
    from deployiq.db import session_scope
    from deployiq.models import Incident
    for _ in range(2):
        ingest_browser_error(chrome_error())
    ingest_browser_error(chrome_error(msg="Something else entirely"))
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Incident).where(Incident.kind == "browser_errors")) == 0


def test_failed_deploy_opens_one_incident_and_ingestion_is_idempotent(world):
    from deployiq.db import session_scope
    from deployiq.ingest import poll_once
    from deployiq.models import Deployment, Incident
    poll_once()
    poll_once()
    with session_scope() as db:
        assert db.scalar(select(func.count()).select_from(Deployment)) == 3
        incs = list(db.scalars(select(Incident)))
        assert len(incs) == 1
        assert incs[0].kind == "failed_deploy" and incs[0].impact == "blocked_release"
        assert incs[0].deployment_id == "dep-bad"


def test_intake_rejects_oversized_and_invalid_payloads(db):
    from fastapi.testclient import TestClient
    from deployiq.main import app
    with TestClient(app) as client:
        big = {"message": "x", "stack": "y" * 20000}
        assert client.post("/api/intake/browser-errors", json=big).status_code == 413
        bad = client.post("/api/intake/browser-errors", json={"stack": "no message"})
        assert bad.status_code == 422 and "invalid browser error payload" in bad.text


def test_similar_incidents_found_by_fingerprint(world):
    from deployiq.db import session_scope
    from deployiq.investigation.tools import Toolbox
    from deployiq.models import Incident
    with session_scope() as db:
        first = db.scalar(select(Incident))
        first.status, first.resolution = "resolved", "Set TAX_SERVICE_URL and redeployed."
        again = Incident(project_id="shop", fingerprint=first.fingerprint, kind="failed_deploy", title=first.title)
        db.add(again)
        db.flush()
        again_id = again.id
    out = Toolbox(None, again_id).find_similar_incidents()
    assert out["similar"][0]["incident"] == first.id and out["similar"][0]["score"] == 1.0
    assert out["similar"][0]["resolution"] == "Set TAX_SERVICE_URL and redeployed."
