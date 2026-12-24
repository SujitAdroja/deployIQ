"""Checks every evidence reference and quote against data DeployIQ actually stored or observed.
Evidence that does not match is dropped. `confirmed` survives only with at least two verified
items of different types supporting the cause, one of them a diff, log or config item."""
from __future__ import annotations

import re

from sqlalchemy import select

from ..db import session_scope
from ..models import Deployment, ErrorEvent, Service
from .schema import InvestigationResult
from .tools import Toolbox, dep_text

SHA_RE = re.compile(r"\b[0-9a-f]{7,40}\b")
STRONG_TYPES = {"diff", "log", "config"}


def _norm(s: str) -> str:
    return " ".join((s or "").split())


def _diff_text(tb: Toolbox, ref: str) -> tuple[str | None, str | None]:
    """Find observed diff text for a ref like '<sha>', '<path>@<sha>' or '<base>...<head>'. Returns (text, head_sha)."""
    path = None
    if "@" in ref:
        path, ref = ref.split("@", 1)
    shas = SHA_RE.findall(ref)
    if not shas:
        return None, None
    head = shas[-1]
    texts = []
    for key, text in tb.diffs.items():
        key_head = key.split("...")[-1]
        if key_head.startswith(head) or (len(shas) == 2 and key == f"{shas[0]}...{shas[1]}"):
            texts.append(text)
    if not texts:
        return None, head
    text = "\n".join(texts)
    if path:
        sections = [sec for sec in text.split("--- ") if sec.startswith(path.strip())]
        text = "\n".join(sections) if sections else ""
    return text, head


def verify(result: InvestigationResult, tb: Toolbox, incident_id: int) -> tuple[InvestigationResult, list[dict], dict]:
    report = {"checked": 0, "verified": 0, "rejected": [], "notes": [], "original_status": result.status}
    with session_scope() as db:
        # ---- cause references
        cause_dep = db.get(Deployment, result.cause_deployment) if result.cause_deployment else None
        if result.cause_deployment and not cause_dep:
            report["notes"].append(f"cause_deployment {result.cause_deployment} does not exist; removed")
            result.cause_deployment = None
        if result.cause_service and not db.get(Service, result.cause_service):
            report["notes"].append(f"cause_service {result.cause_service} does not exist; removed")
            result.cause_service = None
        if cause_dep:
            if result.cause_service and result.cause_service != cause_dep.service_id:
                report["notes"].append("cause_service did not match the cause deployment's service; corrected")
            result.cause_service = cause_dep.service_id
            if result.cause_commit and cause_dep.commit_sha and not cause_dep.commit_sha.startswith(result.cause_commit):
                report["notes"].append("cause_commit did not match the cause deployment's commit; replaced")
            result.cause_commit = cause_dep.commit_sha
        error_text = "\n".join(f"{e.message}\n{e.stack}" for e in db.scalars(
            select(ErrorEvent).where(ErrorEvent.incident_id == incident_id)))

        # ---- evidence
        records, kept = [], []
        for item in result.evidence:
            report["checked"] += 1
            source, related = None, False
            if item.type == "log":
                dep_id = item.ref.split()[0].split(":")[0]
                dep = db.get(Deployment, dep_id)
                source = dep.logs_text if dep else None
                related = bool(cause_dep and dep and dep.id == cause_dep.id)
            elif item.type == "deployment":
                dep = db.get(Deployment, item.ref.split()[0].split(":")[0])
                source = dep_text(dep) if dep else None
                related = bool(cause_dep and dep and dep.id == cause_dep.id)
            elif item.type == "diff":
                source, head = _diff_text(tb, item.ref)
                related = bool(head and result.cause_commit and result.cause_commit.startswith(head))
            elif item.type == "config":
                svc_id = item.ref.split(":")[0].strip()
                source = tb.configs.get(svc_id)
                related = svc_id == result.cause_service
            elif item.type == "error":
                source = error_text or None
                related = True
            quote = _norm(item.quote)
            ok = bool(source) and len(quote.replace(" ", "")) >= 3 and quote in _norm(source)
            if not ok:
                reason = "reference not found in stored data" if not source else "quote does not appear in the referenced data"
                report["rejected"].append({"type": item.type, "ref": item.ref, "quote": item.quote[:300], "reason": reason})
                continue
            report["verified"] += 1
            kept.append(item)
            records.append({"type": item.type, "ref": item.ref, "quote": item.quote, "why": item.why,
                            "verified": True, "supports_cause": related, "verify_note": "quote matched stored data"})
        result.evidence = kept

        # ---- ruled out must reference real deployments
        result.ruled_out = [r for r in result.ruled_out if db.get(Deployment, r.deployment)]

    supporting = {r["type"] for r in records if r["supports_cause"]}
    if result.status == "confirmed":
        if len(supporting) < 2 or not (supporting & STRONG_TYPES) or not result.cause_service:
            result.status = "hypothesis"
            result.confidence = "medium" if result.confidence == "high" else result.confidence
            report["notes"].append("downgraded to hypothesis: confirmed needs two verified supporting items of "
                                   "different types, one of them a diff, log or config item")
    if result.status != "inconclusive" and (not records or not result.cause_service):
        result.status = "inconclusive"
        result.confidence = "low"
        report["notes"].append("no verified evidence for a cause; marked inconclusive")
    report["final_status"] = result.status
    return result, records, report
