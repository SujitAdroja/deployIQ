"""Rules engine: deterministic reasoning from evidence, using the same read-only tools as the LLM.

It never sees scenario IDs or labels. It reads the failing source line named in the stack trace,
works out which property was missing, follows the page's recent API calls to upstream services,
and scores every recent deployment (including unrelated ones) by what its diff actually changed.
"""
from __future__ import annotations

import re
from collections import Counter
from datetime import datetime, timedelta
from urllib.parse import urlparse

from ..config import get_settings
from .schema import EvidenceItem, InvestigationResult, ProposedAction, RuledOut
from .tools import Toolbox

ENV_PATTERNS = [
    re.compile(r"KeyError: ['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
    re.compile(r"(?i:missing|required)(?: required)? (?i:environment|env) (?i:variable|var)[:\s]+['\"]?([A-Z][A-Z0-9_]{2,})"),
    re.compile(r"(?i:environment|env) (?i:variable|var) ['\"]?([A-Z][A-Z0-9_]{2,})['\"]? (?:is )?(?:not set|missing|undefined|required)"),
    re.compile(r"process\.env\.([A-Z][A-Z0-9_]{2,}) is (?:undefined|not set)"),
]
EXCEPTION_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception)): (.+)$")
STRONG_SCORE = 5


def _dt(value: str | None) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(value.replace("Z", ""))


def _added(patch: str) -> list[str]:
    return [l[1:] for l in (patch or "").splitlines() if l.startswith("+") and not l.startswith("+++")]


def _removed(patch: str) -> list[str]:
    return [l[1:] for l in (patch or "").splitlines() if l.startswith("-") and not l.startswith("---")]


def extract_property(message: str, line: str | None) -> tuple[str | None, str | None]:
    """From a TypeError and the failing source line, return (missing property, expression).

    Chrome: "Cannot read properties of undefined (reading 'toFixed')" with `order.total.toFixed(2)`
    -> ("total", "order.total"). Firefox: "order.total is undefined" -> ("total", "order.total").
    """
    m = re.search(r"reading '([^']+)'", message or "")
    if m and line:
        acc = re.escape(m.group(1))
        mm = re.search(r"([A-Za-z_$][\w$]*(?:\??\.[A-Za-z_$][\w$]*|\[['\"][^'\"]+['\"]\])*)\s*\??\.\s*" + acc + r"\b", line)
        if mm:
            expr = mm.group(1)
            parts = [p.strip("'\"]") for p in re.split(r"\??\.|\[", expr)]
            return (parts[-1] if len(parts) > 1 else None), expr
    m = re.search(r"([\w$.]+) is (?:undefined|null)", message or "")
    if m:
        expr = m.group(1)
        return (expr.split(".")[-1] if "." in expr else None), expr
    return None, None


def property_pattern(prop: str) -> re.Pattern:
    p = re.escape(prop)
    return re.compile(r"[\"']" + p + r"[\"']\s*:|\b" + p + r"\s*=(?!=)|\." + p + r"\b|\[[\"']" + p + r"[\"']\]")


def extract_missing_env(log_text: str) -> tuple[str | None, str | None]:
    """Return (variable name, the exact log line that names it), last match wins."""
    found = (None, None)
    for line in (log_text or "").splitlines():
        for pat in ENV_PATTERNS:
            m = pat.search(line)
            if m:
                found = (m.group(1), line.strip())
    return found


class RulesEngine:
    name = "rules"

    def investigate(self, incident: dict, tb: Toolbox) -> InvestigationResult:
        if incident["kind"] == "failed_deploy":
            result = self._failed_deploy(incident, tb)
        else:
            result = self._runtime_error(incident, tb)
        similar = tb.find_similar_incidents().get("similar", [])
        if similar:
            s0 = similar[0]
            tb.note(f"Seen before: incident #{s0['incident']} ({s0['status']}, opened {s0['opened_at']})"
                    + (f", resolved: {s0['resolution']}" if s0.get("resolution") else "") + ".")
        return result

    # ------------------------------------------------------------------ runtime errors
    def _runtime_error(self, incident: dict, tb: Toolbox) -> InvestigationResult:
        s = get_settings()
        errs = tb.get_error_events()
        events = errs.get("events") or []
        if not events:
            return _inconclusive("No browser error events are attached to this incident.")
        message = Counter(e["message"] for e in events).most_common(1)[0][0]
        rep = next(e for e in events if e["message"] == message)
        frame = rep.get("top_frame")
        symptom = rep.get("service") or incident.get("service_id")
        release = rep.get("release")
        first_seen = _dt(errs.get("first_seen")) or datetime.utcnow()

        topo = tb.get_service_links()
        services = {sv["id"]: sv for sv in topo.get("services", [])}
        host_to_service = {urlparse(sv["url"]).netloc: sv["id"] for sv in services.values() if sv.get("url")}

        # 1. The failing source line and the property it uses.
        repo_path = line_text = prop = expr = None
        if frame and symptom in services and release:
            root = (services[symptom].get("root_dir") or "").strip("/")
            repo_path = f"{root}/{frame['path'].lstrip('/')}" if root else frame["path"].lstrip("/")
            out = tb.read_file_at_commit(repo_path, release, max(1, frame["line"] - 2), frame["line"] + 2)
            for l in out.get("lines", []):
                num, _, text = l.partition(": ")
                if num == str(frame["line"]):
                    line_text = text
            prop, expr = extract_property(message, line_text)
            if line_text:
                tb.note(f"Stack trace points at {repo_path}:{frame['line']} in release {release[:7]}: `{line_text.strip()}`."
                        + (f" The value `{expr}` is undefined, so the page expected a `{prop}` property." if prop else ""))
        else:
            tb.note("The error has no usable stack frame or release; scoring deployments by timing only.")

        # 2. Upstream services the page called just before failing.
        upstream: dict[str, list[dict]] = {}
        for c in rep.get("recent_calls") or []:
            sid = host_to_service.get(c.get("host"))
            if sid and sid != symptom:
                upstream.setdefault(sid, []).append(c)
        for link in topo.get("links", []):
            if link["from"] == symptom:
                upstream.setdefault(link["to"], [])
        if upstream:
            parts = []
            for sid, calls in upstream.items():
                desc = ", ".join(f"{c['method']} {c['path']} -> {c['status']}" for c in calls[-3:]) or "linked"
                parts.append(f"{sid} ({desc})")
            tb.note("Before the error the page called: " + "; ".join(parts) + ".")

        # 3. Score every deployment that went live shortly before the first error.
        window = timedelta(minutes=s.candidate_window_min)
        deps = tb.get_recent_deployments(since_minutes=max(180, s.candidate_window_min * 3))
        scored, ruled_out = [], []
        for d in deps:
            fin = _dt(d.get("finished_at"))
            if d["status"] not in {"live", "superseded"}:
                if d["status"] == "failed" and fin and first_seen - window <= fin <= first_seen:
                    ruled_out.append(RuledOut(deployment=d["id"], why="Failed and never served traffic."))
                continue
            if not fin or fin > first_seen + timedelta(seconds=5) or fin < first_seen - window:
                continue
            scored.append(self._score_runtime(d, tb, first_seen, symptom, upstream, repo_path, line_text, prop, frame))

        if not scored:
            return _inconclusive("No deployment went live in the window before the first error.", ruled_out)
        scored.sort(key=lambda x: -x["score"])
        best = scored[0]
        second = scored[1]["score"] if len(scored) > 1 else 0
        for other in scored[1:]:
            ruled_out.append(RuledOut(deployment=other["dep"]["id"], why=other["why_not"]))

        if best["score"] < 3:
            res = _inconclusive("Several deployments went live before the error, but none of their diffs touch the "
                                "failing code path or remove what it reads.", ruled_out)
            res.evidence = [EvidenceItem(type="error", ref=str(rep["id"]), quote=message, why="The failing browser error.")]
            return res

        dep = best["dep"]
        status = "confirmed" if best["score"] >= STRONG_SCORE and best["score"] - second >= 3 else "hypothesis"
        confidence = "high" if status == "confirmed" else "medium"
        evidence = [EvidenceItem(type="error", ref=str(rep["id"]), quote=message,
                                 why=f"Seen {errs['count']} times when investigated; thrown at {repo_path}:{frame['line']}" if frame else "The failing browser error.")]
        if frame:
            loc = f"{frame['path'].rsplit('/', 1)[-1]}:{frame['line']}:"
            if loc in rep.get("stack", ""):
                evidence.append(EvidenceItem(type="error", ref=str(rep["id"]), quote=loc,
                                             why=f"Top stack frame: {frame['function']} at line {frame['line']}"
                                                 + (f" (`{line_text.strip()}`)" if line_text else "")))
        evidence += best["evidence"]
        evidence.append(EvidenceItem(type="deployment", ref=dep["id"], quote=f"commit={dep['commit']}",
                                     why=f"{dep['provider'].title()} reports this deploy as {dep['provider_status']}; "
                                         f"it went live shortly before the first error."))

        actions = [ProposedAction(type="rollback", why=f"Return {dep['service']} to the last version that worked.",
                                  risk="Low: restores code that served traffic until shortly before the incident.")]
        if best.get("fix"):
            actions.append(ProposedAction(type="pull_request", why=best["fix"]["why"], risk=best["fix"]["risk"],
                                          params=best["fix"]["params"]))
        verify = ["A real browser checkout completes and shows an order total.",
                  f"No new \"{message}\" errors after the change.",
                  f"{dep['service']} serves a commit other than {dep['commit'][:7]}."]
        affected = sorted({symptom, dep["service"]} - {None})
        summary = best["summary"].format(message=message)
        return InvestigationResult(
            summary=summary, status=status, confidence=confidence, cause_service=dep["service"],
            cause_deployment=dep["id"], cause_commit=dep["commit"], affected_services=affected, evidence=evidence,
            ruled_out=ruled_out, actions=actions, verify=verify)

    def _score_runtime(self, d, tb, first_seen, symptom, upstream, repo_path, line_text, prop, frame) -> dict:
        score, reasons, evidence, fix = 0, [], [], None
        fin = _dt(d["finished_at"])
        gap = (first_seen - fin).total_seconds()
        score += 1
        reasons.append(f"went live {max(0, int(gap))}s before the first error")
        cmp = tb.compare_deployments(d["id"])
        files = cmp.get("files") or []
        sha = d["commit"]
        msg = d.get("message") or ""
        summary = None
        why_not = None
        changed = ", ".join(f["filename"] for f in files) or "nothing comparable"
        if cmp.get("error"):
            why_not = f"No earlier deployment of {d['service']} to compare with ({cmp['error']})."
        elif d["service"] == symptom:
            target = next((f for f in files if f["filename"] == repo_path), None)
            if target and line_text and any(a.strip() == line_text.strip() for a in _added(target["patch"])):
                score += STRONG_SCORE
                evidence.append(EvidenceItem(type="diff", ref=f"{repo_path}@{sha}", quote=line_text.strip(),
                                             why=f"This commit added the exact line that throws ({repo_path}:{frame['line']})."))
                removed = _removed(target["patch"])
                fix = {"why": f"Revert the change to {repo_path} from {sha[:7]}.",
                       "risk": "Low: restores the previous version of the changed lines; other changes stay.",
                       "params": {"kind": "revert_file_change", "file": repo_path, "commit": sha}}
                summary = (f"The {d['service']} deploy {d['id']} (commit {sha[:7]}, \"{msg}\") changed {repo_path} line "
                           f"{frame['line']} to `{line_text.strip()}`. At runtime that value is undefined, so checkout throws "
                           f"\"{{message}}\" in the browser." + (f" The line it replaced was `{removed[0].strip()}`." if removed else "")
                           + f" The deploy itself succeeded, so {d['provider'].title()} shows it as healthy.")
            elif target:
                score += 2
                reasons.append(f"changed {repo_path} but not the failing line")
                why_not = f"Changed {repo_path}, but not line {frame['line']} where the error is thrown."
            else:
                why_not = (f"Only changed {changed}; did not touch {repo_path or 'the failing file'}"
                           + (f" or line {frame['line']}" if frame else "") + ".")
        elif d["service"] in upstream:
            if prop:
                pat = property_pattern(prop)
                for f in files:
                    rem = [l for l in _removed(f["patch"]) if pat.search(l)]
                    still = [l for l in _added(f["patch"]) if pat.search(l)]
                    if rem and not still:
                        score += STRONG_SCORE
                        evidence.append(EvidenceItem(type="diff", ref=f"{f['filename']}@{sha}", quote=rem[0].strip(),
                                                     why=f"Removed the `{prop}` field that the page reads."))
                        renamed = self._renamed_key(prop, rem[0], _added(f["patch"]))
                        if renamed:
                            new_key, new_line = renamed
                            evidence.append(EvidenceItem(type="diff", ref=f"{f['filename']}@{sha}", quote=new_line.strip(),
                                                         why=f"The same value is now returned as `{new_key}`."))
                            fix = {"why": f"Return `{prop}` again alongside `{new_key}` so existing clients keep working.",
                                   "risk": "Low: additive change to the response; nothing is removed.",
                                   "params": {"kind": "restore_field", "file": f["filename"], "old_key": prop,
                                              "new_key": new_key, "commit": sha}}
                            change = f"renamed the response field `{prop}` to `{new_key}`"
                        else:
                            fix = None
                            change = f"removed the response field `{prop}`"
                        calls = ", ".join(sorted({f"{c['method']} {c['path']}" for c in upstream[d['service']]})) or "the API"
                        summary = (f"The {d['service']} deploy {d['id']} (commit {sha[:7]}, \"{msg}\") {change} in "
                                   f"{f['filename']}. The page still reads `{prop}` after calling {calls}"
                                   + (f" (`{line_text.strip()}` in {repo_path})" if line_text else "")
                                   + ", so checkout throws \"{message}\" in the browser. Both providers report their deploys "
                                     "as successful because the API still answers 200.")
                        break
                if not summary:
                    why_not = f"Upstream of the page, but its diff ({changed}) does not remove or rename `{prop}`."
            else:
                why_not = f"Upstream of the page, but the failing property could not be determined; diff touched {changed}."
        else:
            why_not = f"{d['service']} is not on the failing request path; its diff touched {changed}."
        if summary is None:
            summary = (f"{d['service']} deploy {d['id']} ({sha[:7]}) is the most likely cause by timing, but its diff "
                       f"does not clearly explain \"{{message}}\".")
        return {"dep": d, "score": score, "evidence": evidence, "summary": summary, "fix": fix,
                "why_not": why_not or f"Weaker match ({'; '.join(reasons)})."}

    @staticmethod
    def _renamed_key(prop: str, removed_line: str, added: list[str]) -> tuple[str, str] | None:
        m = re.search(r"[\"']" + re.escape(prop) + r"[\"']\s*:\s*(.+)$", removed_line.strip())
        value = m.group(1).strip() if m else None
        for line in added:
            km = re.search(r"[\"']([A-Za-z_][\w]*)[\"']\s*:\s*(.+)$", line.strip())
            if not km or km.group(1) == prop:
                continue
            if (value and km.group(2).strip() == value) or prop in km.group(1):
                return km.group(1), line
        return None

    # ------------------------------------------------------------------ failed deploys
    def _failed_deploy(self, incident: dict, tb: Toolbox) -> InvestigationResult:
        dep_id = incident.get("deployment_id")
        deps = tb.get_recent_deployments()
        dep = next((d for d in deps if d["id"] == dep_id), None)
        if not dep:
            return _inconclusive(f"Failed deployment {dep_id} is not in recent history.")
        service = dep["service"]
        tb.get_deployment_logs(dep_id)
        log_text = tb.logs.get(dep_id, "")
        var, var_line = extract_missing_env(log_text)
        exc_line = None
        for line in log_text.splitlines():
            if EXCEPTION_LINE.match(line.strip()):
                exc_line = line.strip()
        cfg_names: list[str] = []
        if var:
            cfg = tb.list_env_var_names(service)
            cfg_names = cfg.get("names", [])
        cmp = tb.compare_deployments(dep_id)
        cause_commit, added_line = dep["commit"], None
        for c in reversed(cmp.get("commits") or []):
            diff = tb.get_commit_diff(c["sha"])
            needle = var or (exc_line.split(":", 1)[-1].strip(" '\"") if exc_line else None)
            hits = [a for f in diff.get("files", []) for a in _added(f["patch"]) if needle and needle in a]
            if hits:
                cause_commit, added_line = c["sha"], hits[0]
                break
        live_now = next((d for d in deps if d["service"] == service and d["status"] == "live"), None)
        ruled_out = []
        for d in deps:
            if d["id"] == dep_id:
                continue
            if d["service"] != service:
                fin = _dt(d.get("finished_at"))
                ruled_out.append(RuledOut(deployment=d["id"], why=f"Different service ({d['service']}); the failure is in "
                                                                  f"{service}'s own startup log."))
            elif live_now and d["id"] == live_now["id"]:
                ruled_out.append(RuledOut(deployment=d["id"], why="Previous version; started fine and is still serving."))
        ruled_out = ruled_out[:8]
        evidence: list[EvidenceItem] = []
        serving = (f" The previous deploy {live_now['id']} ({live_now['commit'][:7]}) is still serving, so this is a "
                   f"blocked release, not an outage." if live_now else " No other version is serving.")
        if var:
            evidence.append(EvidenceItem(type="log", ref=dep_id, quote=var_line, why=f"The process exits at startup because {var} is not set."))
            missing = var not in cfg_names
            if missing and cfg_names is not None:
                evidence.append(EvidenceItem(type="config", ref=service, quote=", ".join(cfg_names),
                                             why=f"{var} is not among the variable names configured on {service}."))
            if added_line:
                evidence.append(EvidenceItem(type="diff", ref=cause_commit, quote=added_line.strip(),
                                             why=f"This commit started reading {var}."))
            evidence.append(EvidenceItem(type="deployment", ref=dep_id, quote=f"provider_status={dep['provider_status']}",
                                         why="The provider marked the deploy as failed."))
            if missing:
                status, conf = ("confirmed", "high") if added_line else ("hypothesis", "medium")
                summary = (f"The {service} deploy {dep_id} failed at startup because the environment variable {var} is not "
                           f"set. Commit {cause_commit[:7]} (\"{dep.get('message') or ''}\") reads it, but {var} is not "
                           f"configured on {service}.{serving}")
                actions = [ProposedAction(type="set_env_var", why=f"Set {var} on {service}, then redeploy.",
                                          risk="Low once the correct value is known. DeployIQ never invents a value.",
                                          params={"service": service, "name": var})]
                verify = [f"{var} appears in {service}'s environment variable names.",
                          f"A new {service} deploy goes live and passes its health check.",
                          "A real browser checkout still completes."]
            else:
                status, conf = "hypothesis", "medium"
                summary = (f"The {service} deploy {dep_id} failed with \"{var_line}\", but {var} is configured on the "
                           f"service. The value may be wrong or the variable may be scoped elsewhere.{serving}")
                actions, verify = [], [f"Check the value of {var} in the provider dashboard."]
        elif exc_line:
            evidence.append(EvidenceItem(type="log", ref=dep_id, quote=exc_line, why="Last exception in the deploy log."))
            if added_line:
                evidence.append(EvidenceItem(type="diff", ref=cause_commit, quote=added_line.strip(), why="Introduced by this commit."))
            status, conf = "hypothesis", "medium"
            summary = f"The {service} deploy {dep_id} failed with \"{exc_line}\".{serving}"
            actions, verify = [], ["A new deploy goes live and passes its health check."]
        else:
            return _inconclusive(f"The {service} deploy {dep_id} failed, but its logs do not name an exception or a "
                                 f"missing setting.{serving}", ruled_out)
        return InvestigationResult(summary=summary, status=status, confidence=conf, cause_service=service,
                                   cause_deployment=dep_id, cause_commit=cause_commit, affected_services=[service],
                                   evidence=evidence, ruled_out=ruled_out, actions=actions, verify=verify)


def _inconclusive(summary: str, ruled_out: list[RuledOut] | None = None) -> InvestigationResult:
    return InvestigationResult(summary=summary, status="inconclusive", confidence="low", ruled_out=ruled_out or [],
                               verify=["Gather more evidence: check recent deployments and logs manually."])
