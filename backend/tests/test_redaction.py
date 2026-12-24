"""Secret redaction, and env var values never reaching storage or the model."""
import json

from deployiq.redact import redact, redact_text


def test_redacts_common_secrets():
    text = ("DATABASE_URL=postgres://shop:hunter2@db.internal:5432/shop\n"
            "Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456\n"
            "API_KEY = sk_live_51Habcdefghijklmnop\n"
            "PASSWORD='p@ss w0rd'\n"
            "github token ghp_abcdefghijklmnopqrstuvwxyz0123456789\n"
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEow\nabc\n-----END RSA PRIVATE KEY-----\n"
            "jwt eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U\n"
            "render rnd_abcdefghijklmnopqrstu and anthropic sk-ant-api03-abcdefghijklmnop")
    out = redact_text(text)
    for secret in ["hunter2", "abcdefghijklmnopqrstuvwxyz123456", "sk_live_51H", "p@ss", "ghp_", "MIIEow",
                   "eyJhbGci", "rnd_abc", "sk-ant-api03"]:
        assert secret not in out, secret
    assert "postgres://shop:[REDACTED]@db.internal" in out
    assert "KeyError: 'TAX_SERVICE_URL'" == redact_text("KeyError: 'TAX_SERVICE_URL'")


def test_redact_structures_and_secret_keys():
    out = redact({"env": {"STRIPE_SECRET": "abc", "LOG_LEVEL": "info"}, "list": ["token=xyz123"]})
    assert out["env"]["STRIPE_SECRET"] == "[REDACTED]" and out["env"]["LOG_LEVEL"] == "info"
    assert out["list"] == ["token=[REDACTED]"]


def test_env_values_never_stored_or_sent(world):
    """Values configured in the fake provider never appear in the DB or in tool output."""
    from sqlalchemy import select
    from deployiq.db import session_scope, get_engine
    from deployiq.investigation.tools import Toolbox
    from deployiq.models import Incident
    from deployiq.investigation.runner import run_investigation, claim
    from deployiq.models import Investigation
    with session_scope() as db:
        inv_id = db.scalar(select(Investigation.id))
    assert claim(inv_id)
    run_investigation(inv_id)
    tb = Toolbox(None)
    out = tb.list_env_var_names("shop-api")
    assert out["names"] == ["DATABASE_URL", "LOG_LEVEL", "PAYMENTS_SECRET_KEY"]
    dump = json.dumps(out)
    # Dump the whole database and search for the configured values.
    with get_engine().connect() as conn:
        rows = []
        for table in ["deployments", "services", "investigation_steps", "investigations", "evidence", "actions", "audit_log"]:
            rows += [repr(r) for r in conn.exec_driver_sql(f"select * from {table}")]
    blob = "\n".join(rows) + dump
    for value in ["hunter2", "sk_test_abcdefghijkl123456", "postgres://shop"]:
        assert value not in blob, value
