"""Provider-shaped HTTP APIs served by the simulator on :9000.

/vercel/...  Vercel-style REST shapes (ms timestamps, READY/ERROR states, pagination.next -> until)
/render/...  Render-style REST shapes (ISO timestamps, build_in_progress/live/deactivated, cursors)
/github/...  GitHub-style REST shapes backed by the real local git repo
/sim/...     Simulator controls (reset, scenarios, generated traffic)
"""
from __future__ import annotations

import asyncio
import base64
import logging
import shutil
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from . import gitrepo, scenarios, traffic
from .config import HOST, PYTHON, REPO_NAME, REPO_OWNER, SIM_PORT, WORKTREES
from .engine import OWNER_ID, Deploy, Engine, Service, iso, now_ts, rand_id

log = logging.getLogger("sim.api")
engine = Engine()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    await engine.startup()
    yield
    await engine.shutdown()


app = FastAPI(title="DeployIQ provider simulator", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173"],
                   allow_methods=["*"], allow_headers=["*"])


def require_token(request: Request) -> None:
    auth = request.headers.get("authorization", "")
    if not auth.lower().startswith("bearer ") or len(auth) < 8:
        raise HTTPException(status_code=401, detail={"error": {"code": "unauthorized", "message": "missing bearer token"}})


def ms(ts: float | None) -> int | None:
    return int(ts * 1000) if ts is not None else None


def iso_us(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")


def parse_iso(value: str) -> float:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def svc_or_404(service_id: str, provider: str) -> Service:
    svc = engine.services.get(service_id)
    if not svc or svc.provider != provider:
        raise HTTPException(status_code=404, detail={"error": {"code": "not_found", "message": "service not found"}})
    return svc


# ============================================================================ Vercel
vercel = APIRouter(prefix="/vercel", dependencies=[Depends(require_token)])

VERCEL_STATE = {"queued": "QUEUED", "building": "BUILDING", "deploying": "BUILDING", "live": "READY",
                "superseded": "READY", "failed_build": "ERROR", "failed_start": "ERROR", "cancelled": "CANCELED"}


def vercel_deployment(d: Deploy) -> dict:
    svc = engine.services[d.service_id]
    state = VERCEL_STATE[d.status]
    return {
        "uid": d.id, "name": svc.name, "url": f"{svc.name}-{d.id[4:13].lower()}.vercel.sim",
        "created": ms(d.created_at), "createdAt": ms(d.created_at), "buildingAt": ms(d.building_at),
        "ready": ms(d.finished_at) if state == "READY" else None,
        "state": state, "readyState": state, "type": "LAMBDAS", "target": "production", "source": "git",
        "creator": {"uid": "usr_sim0001", "username": d.author_name.lower().replace(" ", "")},
        "meta": {
            "githubCommitSha": d.commit_sha, "githubCommitMessage": d.commit_message,
            "githubCommitAuthorName": d.author_name, "githubCommitRef": "main",
            "githubOrg": REPO_OWNER, "githubRepo": REPO_NAME,
        },
        "inspectorUrl": f"http://{HOST}:{SIM_PORT}/vercel/inspect/{d.id}",
        "isRollbackCandidate": d.status in {"live", "superseded"},
    }


def vercel_project(svc: Service) -> dict:
    live = engine.deploys.get(svc.live_deploy_id or "")
    return {
        "id": svc.id, "name": svc.name, "framework": None, "accountId": "team_sim0001",
        "createdAt": ms(svc.created_at), "updatedAt": ms(svc.updated_at),
        "link": {"type": "github", "org": REPO_OWNER, "repo": REPO_NAME, "productionBranch": "main"},
        "rootDirectory": svc.root_dir,
        "targets": {"production": {"id": live.id, "readyState": "READY", "alias": [f"{HOST}:{svc.public_port}"]}} if live else {},
        "live": bool(live),
        "simulator": {"autoPromote": svc.auto_deploy, "publicUrl": f"http://{HOST}:{svc.public_port}"},
    }


@vercel.get("/v9/projects")
@vercel.get("/v10/projects")
def v_projects():
    projects = [vercel_project(s) for s in engine.services.values() if s.provider == "vercel"]
    return {"projects": projects, "pagination": {"count": len(projects), "next": None, "prev": None}}


@vercel.get("/v9/projects/{project_id}")
def v_project(project_id: str):
    return vercel_project(svc_or_404(project_id, "vercel"))


@vercel.get("/v6/deployments")
@vercel.get("/v7/deployments")
def v_deployments(projectId: str | None = None, limit: int = 20, until: int | None = None, since: int | None = None):
    limit = max(1, min(limit, 100))
    items = [d for d in engine.deploys.values() if engine.services[d.service_id].provider == "vercel"
             and (projectId is None or d.service_id == projectId)]
    items.sort(key=lambda d: d.created_at, reverse=True)
    if until is not None:
        items = [d for d in items if ms(d.created_at) < until]
    if since is not None:
        items = [d for d in items if ms(d.created_at) > since]
    page, rest = items[:limit], items[limit:]
    return {
        "deployments": [vercel_deployment(d) for d in page],
        "pagination": {"count": len(page), "next": ms(page[-1].created_at) if rest and page else None, "prev": None},
    }


@vercel.get("/v13/deployments/{deployment_id}")
def v_deployment(deployment_id: str):
    d = engine.deploys.get(deployment_id)
    if not d or engine.services[d.service_id].provider != "vercel":
        raise HTTPException(404, {"error": {"code": "not_found", "message": "deployment not found"}})
    return vercel_deployment(d)


@vercel.get("/v3/deployments/{deployment_id}/events")
def v_events(deployment_id: str, limit: int = -1, since: int | None = None):
    d = engine.deploys.get(deployment_id)
    if not d:
        raise HTTPException(404, {"error": {"code": "not_found", "message": "deployment not found"}})
    events = []
    for line in engine.logs:
        if line["deploy_id"] != d.id:
            continue
        if since is not None and ms(line["ts"]) <= since:
            continue
        events.append({
            "type": "stderr" if line["level"] == "error" else "stdout",
            "created": ms(line["ts"]),
            "payload": {"id": f"evt_{line['seq']}", "text": line["message"], "date": ms(line["ts"]),
                        "deploymentId": d.id, "serial": str(line["seq"]),
                        "info": {"type": "build" if line["type"] == "build" else "runtime"}},
        })
    if limit and limit > 0:
        events = events[-limit:]
    return events


@vercel.get("/v9/projects/{project_id}/env")
def v_env(project_id: str):
    svc = svc_or_404(project_id, "vercel")
    return {"envs": [{"id": f"env_{i}", "key": k, "value": v, "type": "encrypted", "target": ["production"]}
                     for i, (k, v) in enumerate(svc.env.items())]}


@vercel.post("/v1/projects/{project_id}/rollback/{deployment_id}", status_code=201)
async def v_rollback(project_id: str, deployment_id: str):
    svc = svc_or_404(project_id, "vercel")
    try:
        await engine.vercel_rollback(svc, deployment_id)
    except ValueError as exc:
        raise HTTPException(422, {"error": {"code": "invalid_rollback", "message": str(exc)}}) from exc
    except RuntimeError as exc:
        raise HTTPException(409, {"error": {"code": "rollback_failed", "message": str(exc)}}) from exc
    return {}


# ============================================================================ Render
render = APIRouter(prefix="/render/v1", dependencies=[Depends(require_token)])

RENDER_STATUS = {"queued": "created", "building": "build_in_progress", "deploying": "update_in_progress",
                 "live": "live", "superseded": "deactivated", "failed_build": "build_failed",
                 "failed_start": "update_failed", "cancelled": "canceled"}
RENDER_TRIGGER = {"new_commit": "new_commit", "rollback": "rollback", "manual": "api"}


def render_service(svc: Service) -> dict:
    return {
        "id": svc.id, "name": svc.name, "type": "web_service", "ownerId": OWNER_ID, "slug": svc.name,
        "repo": f"https://github.com/{REPO_OWNER}/{REPO_NAME}", "branch": "main", "rootDir": svc.root_dir,
        "autoDeploy": "yes" if svc.auto_deploy else "no", "suspended": "not_suspended",
        "createdAt": iso(svc.created_at), "updatedAt": iso(svc.updated_at),
        "dashboardUrl": f"http://{HOST}:{SIM_PORT}/render/dashboard/{svc.id}",
        "serviceDetails": {"url": f"http://{HOST}:{svc.public_port}", "env": "python", "region": "local-sim",
                           "buildCommand": "python -m compileall -q api", "startCommand": "uvicorn app:app"},
    }


def render_deploy(d: Deploy) -> dict:
    return {
        "id": d.id,
        "commit": {"id": d.commit_sha, "message": d.commit_message, "createdAt": iso(d.created_at)},
        "status": RENDER_STATUS[d.status], "trigger": RENDER_TRIGGER.get(d.trigger, "other"),
        "createdAt": iso(d.created_at), "updatedAt": iso(d.updated_at),
        "startedAt": iso(d.building_at), "finishedAt": iso(d.finished_at),
    }


def _cursor_page(items: list, key, cursor: str | None, limit: int) -> list:
    if cursor:
        ids = [key(x) for x in items]
        if cursor in ids:
            items = items[ids.index(cursor) + 1:]
    return items[: max(1, min(limit, 100))]


@render.get("/services")
def r_services(limit: int = 20, cursor: str | None = None):
    items = [s for s in engine.services.values() if s.provider == "render"]
    page = _cursor_page(items, lambda s: s.id, cursor, limit)
    return [{"service": render_service(s), "cursor": s.id} for s in page]


@render.get("/services/{service_id}")
def r_service(service_id: str):
    return render_service(svc_or_404(service_id, "render"))


class ServicePatch(BaseModel):
    autoDeploy: str | None = None


@render.patch("/services/{service_id}")
def r_patch_service(service_id: str, body: ServicePatch):
    svc = svc_or_404(service_id, "render")
    if body.autoDeploy is not None:
        if body.autoDeploy not in {"yes", "no"}:
            raise HTTPException(400, {"message": "autoDeploy must be yes or no"})
        svc.auto_deploy = body.autoDeploy == "yes"
        svc.updated_at = now_ts()
        engine.note(f"{svc.name}: auto-deploy set to {body.autoDeploy}")
        engine.save()
    return render_service(svc)


@render.get("/services/{service_id}/deploys")
def r_deploys(service_id: str, limit: int = 20, cursor: str | None = None):
    svc = svc_or_404(service_id, "render")
    page = _cursor_page(engine.deploys_for(svc.id), lambda d: d.id, cursor, limit)
    return [{"deploy": render_deploy(d), "cursor": d.id} for d in page]


@render.get("/services/{service_id}/deploys/{deploy_id}")
def r_deploy(service_id: str, deploy_id: str):
    svc = svc_or_404(service_id, "render")
    d = engine.deploys.get(deploy_id)
    if not d or d.service_id != svc.id:
        raise HTTPException(404, {"message": "deploy not found"})
    return render_deploy(d)


class TriggerBody(BaseModel):
    commitId: str | None = None
    clearCache: str | None = None


@render.post("/services/{service_id}/deploys", status_code=201)
async def r_trigger(service_id: str, body: TriggerBody):
    svc = svc_or_404(service_id, "render")
    dep = await engine.manual_deploy(svc, body.commitId)
    return render_deploy(dep)


class RollbackBody(BaseModel):
    deployId: str


@render.post("/services/{service_id}/rollback", status_code=201)
async def r_rollback(service_id: str, body: RollbackBody):
    svc = svc_or_404(service_id, "render")
    try:
        dep = await engine.render_rollback(svc, body.deployId)
    except KeyError as exc:
        raise HTTPException(404, {"message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(400, {"message": str(exc)}) from exc
    return render_deploy(dep)


@render.get("/services/{service_id}/env-vars")
def r_env(service_id: str, limit: int = 20, cursor: str | None = None):
    svc = svc_or_404(service_id, "render")
    items = list(svc.env.items())
    page = _cursor_page(items, lambda kv: kv[0], cursor, limit)
    return [{"envVar": {"key": k, "value": v}, "cursor": k} for k, v in page]


class EnvValue(BaseModel):
    value: str


@render.put("/services/{service_id}/env-vars/{key}")
def r_put_env(service_id: str, key: str, body: EnvValue):
    svc = svc_or_404(service_id, "render")
    svc.env[key] = body.value
    svc.updated_at = now_ts()
    engine.note(f"{svc.name}: environment variable {key} set (value hidden)")
    engine.save()
    return {"key": key, "value": body.value}


@render.get("/logs")
def r_logs(ownerId: str, resource: list[str] | None = Query(None), startTime: str | None = None, endTime: str | None = None,
           limit: int = 20, direction: str = "backward", type: list[str] | None = Query(None)):
    if ownerId != OWNER_ID:
        raise HTTPException(403, {"message": "ownerId does not match the token's workspace"})
    if not resource:
        raise HTTPException(400, {"message": "resource is required"})
    end = parse_iso(endTime) if endTime else now_ts()
    start = parse_iso(startTime) if startTime else end - 3600
    limit = max(1, min(limit, 100))
    rows = [l for l in engine.logs if l["service_id"] in resource and start <= l["ts"] <= end
            and (not type or l["type"] in type)]
    rows.sort(key=lambda l: (l["ts"], l["seq"]))
    has_more = len(rows) > limit
    if direction == "backward":
        page = rows[-limit:]
        next_start, next_end = (iso_us(start), iso_us(page[0]["ts"] - 1e-6)) if has_more else (None, None)
    else:
        page = rows[:limit]
        next_start, next_end = (iso_us(page[-1]["ts"] + 1e-6), iso_us(end)) if has_more else (None, None)
    return {
        "hasMore": has_more, "nextStartTime": next_start, "nextEndTime": next_end,
        "logs": [{
            "id": f"log-{l['seq']}", "timestamp": iso_us(l["ts"]), "message": l["message"],
            "labels": [{"name": "resource", "value": l["service_id"]}, {"name": "instance", "value": l["instance"]},
                       {"name": "level", "value": l["level"]}, {"name": "type", "value": l["type"]}],
        } for l in page],
    }


# ============================================================================ GitHub
github = APIRouter(prefix="/github", dependencies=[Depends(require_token)])


def _repo_or_404(owner: str, repo: str) -> None:
    if owner != REPO_OWNER or repo != REPO_NAME:
        raise HTTPException(404, {"message": "Not Found"})


def gh_commit(c: dict, files: list | None = None) -> dict:
    out = {
        "sha": c["sha"],
        "commit": {"message": c["message"], "author": c["author"], "committer": c["committer"]},
        "author": {"login": c["author"]["email"].split("@")[0]},
        "parents": [{"sha": p} for p in c["parents"]],
        "html_url": f"https://github.com/{REPO_OWNER}/{REPO_NAME}/commit/{c['sha']}",
    }
    if files is not None:
        out["files"] = files
        out["stats"] = {"additions": sum(f["additions"] for f in files), "deletions": sum(f["deletions"] for f in files),
                        "total": sum(f["changes"] for f in files)}
    return out


@github.get("/repos/{owner}/{repo}/commits")
def gh_commits(owner: str, repo: str, response: Response, sha: str = "main", per_page: int = 30, page: int = 1,
               path: str | None = None):
    _repo_or_404(owner, repo)
    per_page = max(1, min(per_page, 100))
    if not gitrepo.rev_parse(sha):
        raise HTTPException(404, {"message": "No commit found for SHA: " + sha})
    commits = gitrepo.log(sha, max_count=per_page + 1, skip=(page - 1) * per_page, path=path)
    if len(commits) > per_page:
        response.headers["Link"] = (f'<http://{HOST}:{SIM_PORT}/github/repos/{owner}/{repo}/commits'
                                    f'?sha={sha}&per_page={per_page}&page={page + 1}>; rel="next"')
    return [gh_commit(c) for c in commits[:per_page]]


@github.get("/repos/{owner}/{repo}/commits/{ref}/check-runs")
def gh_check_runs(owner: str, repo: str, ref: str):
    _repo_or_404(owner, repo)
    sha = gitrepo.rev_parse(ref) or ref
    runs = [r for r in engine.check_runs if r["head_sha"] == sha]
    return {"total_count": len(runs), "check_runs": runs}


@github.get("/repos/{owner}/{repo}/commits/{ref}")
def gh_commit_detail(owner: str, repo: str, ref: str):
    _repo_or_404(owner, repo)
    info = gitrepo.commit_info(ref)
    if not info:
        raise HTTPException(422, {"message": f"No commit found for SHA: {ref}"})
    return gh_commit(info, gitrepo.commit_files(info["sha"]))


@github.get("/repos/{owner}/{repo}/compare/{basehead}")
def gh_compare(owner: str, repo: str, basehead: str):
    _repo_or_404(owner, repo)
    if "..." not in basehead:
        raise HTTPException(404, {"message": "Not Found"})
    base, head = basehead.split("...", 1)
    b, h = gitrepo.rev_parse(base), gitrepo.rev_parse(head)
    if not b or not h:
        raise HTTPException(404, {"message": "Not Found"})
    commits = gitrepo.log(f"{b}..{h}", max_count=250)
    behind = len(gitrepo.log(f"{h}..{b}", max_count=250))
    status = "identical" if b == h else ("ahead" if not behind else ("behind" if not commits else "diverged"))
    return {"status": status, "ahead_by": len(commits), "behind_by": behind, "total_commits": len(commits),
            "base_commit": {"sha": b}, "commits": [gh_commit(c) for c in reversed(commits)],
            "files": gitrepo.diff_files(b, h)}


@github.get("/repos/{owner}/{repo}/contents/{path:path}")
def gh_contents(owner: str, repo: str, path: str, ref: str = "main"):
    _repo_or_404(owner, repo)
    text = gitrepo.file_at(ref, path)
    if text is None:
        raise HTTPException(404, {"message": "Not Found"})
    return {"type": "file", "encoding": "base64", "path": path, "name": path.rsplit("/", 1)[-1],
            "sha": gitrepo.blob_sha(ref, path), "size": len(text.encode()),
            "content": base64.b64encode(text.encode()).decode()}


@github.get("/repos/{owner}/{repo}/git/ref/heads/{branch:path}")
def gh_get_ref(owner: str, repo: str, branch: str):
    _repo_or_404(owner, repo)
    sha = gitrepo.rev_parse(f"refs/heads/{branch}")
    if not sha:
        raise HTTPException(404, {"message": "Not Found"})
    return {"ref": f"refs/heads/{branch}", "object": {"sha": sha, "type": "commit"}}


class RefBody(BaseModel):
    ref: str
    sha: str


@github.post("/repos/{owner}/{repo}/git/refs", status_code=201)
def gh_create_ref(owner: str, repo: str, body: RefBody):
    _repo_or_404(owner, repo)
    if not body.ref.startswith("refs/heads/"):
        raise HTTPException(422, {"message": "ref must start with refs/heads/"})
    branch = body.ref[len("refs/heads/"):]
    if gitrepo.rev_parse(body.ref):
        raise HTTPException(422, {"message": "Reference already exists"})
    with gitrepo.WRITE_LOCK:
        gitrepo.git("branch", branch, body.sha)
    return {"ref": body.ref, "object": {"sha": body.sha, "type": "commit"}}


class PutContents(BaseModel):
    message: str
    content: str
    branch: str
    sha: str | None = None


@github.put("/repos/{owner}/{repo}/contents/{path:path}")
def gh_put_contents(owner: str, repo: str, path: str, body: PutContents):
    _repo_or_404(owner, repo)
    if body.branch == "main":
        raise HTTPException(403, {"message": "Simulator: direct writes to main are not allowed"})
    if not gitrepo.rev_parse(f"refs/heads/{body.branch}"):
        raise HTTPException(404, {"message": "Branch not found"})
    current = gitrepo.blob_sha(body.branch, path)
    if current and body.sha != current:
        raise HTTPException(409, {"message": f"{path} does not match {body.sha}"})
    wt = WORKTREES / f"branch-{rand_id('', 8)}"
    with gitrepo.WRITE_LOCK:
        gitrepo.worktree_add(wt, body.branch, branch=body.branch)
        try:
            target = wt / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(base64.b64decode(body.content))
            sha = gitrepo.commit_all(wt, body.message, gitrepo.BOT_AUTHOR)
        finally:
            gitrepo.worktree_remove(wt)
            shutil.rmtree(wt, ignore_errors=True)
    return {"content": {"path": path, "sha": gitrepo.blob_sha(sha, path)},
            "commit": {"sha": sha, "message": body.message}}


class PullBody(BaseModel):
    title: str
    head: str
    base: str
    body: str | None = None


def _pr_view(pr: dict) -> dict:
    return {**pr, "head": {"ref": pr["head_ref"], "sha": gitrepo.rev_parse(pr["head_ref"])},
            "base": {"ref": pr["base_ref"], "sha": gitrepo.rev_parse(pr["base_ref"])}}


@github.post("/repos/{owner}/{repo}/pulls", status_code=201)
async def gh_create_pull(owner: str, repo: str, body: PullBody):
    _repo_or_404(owner, repo)
    head_sha = gitrepo.rev_parse(body.head)
    if not head_sha or not gitrepo.rev_parse(body.base):
        raise HTTPException(422, {"message": "head or base branch not found"})
    number = len(engine.prs) + 1
    pr = {"number": number, "state": "open", "merged": False, "title": body.title, "body": body.body or "",
          "head_ref": body.head, "base_ref": body.base, "created_at": iso(now_ts()),
          "html_url": f"https://github.com/{REPO_OWNER}/{REPO_NAME}/pull/{number}",
          "user": {"login": "deployiq[bot]"}}
    engine.prs.append(pr)
    engine.note(f"GitHub: pull request #{number} opened ({body.head} -> {body.base})")
    engine.save()
    asyncio.create_task(_run_checks(head_sha))
    return _pr_view(pr)


@github.get("/repos/{owner}/{repo}/pulls")
def gh_pulls(owner: str, repo: str, state: str = "open"):
    _repo_or_404(owner, repo)
    return [_pr_view(p) for p in engine.prs if state == "all" or p["state"] == state]


@github.get("/repos/{owner}/{repo}/pulls/{number}")
def gh_pull(owner: str, repo: str, number: int):
    _repo_or_404(owner, repo)
    pr = next((p for p in engine.prs if p["number"] == number), None)
    if not pr:
        raise HTTPException(404, {"message": "Not Found"})
    return _pr_view(pr)


@github.get("/repos/{owner}/{repo}/pulls/{number}/files")
def gh_pull_files(owner: str, repo: str, number: int):
    pr = gh_pull(owner, repo, number)
    base = gitrepo.git("merge-base", pr["base"]["sha"], pr["head"]["sha"]).strip()
    return gitrepo.diff_files(base, pr["head"]["sha"])


async def _run_checks(head_sha: str) -> None:
    """Simulated CI: run the sample repo's API tests on the PR head in its own worktree."""
    run = {"id": len(engine.check_runs) + 1, "name": "api-tests", "head_sha": head_sha, "status": "in_progress",
           "conclusion": None, "started_at": iso(now_ts()), "completed_at": None,
           "output": {"title": "Running python -m pytest -q api", "summary": "", "text": ""},
           "app": {"slug": "deployiq-sim-ci"}}
    engine.check_runs.append(run)
    wt = WORKTREES / f"ci-{head_sha[:10]}-{rand_id('', 4)}"
    try:
        await asyncio.to_thread(gitrepo.worktree_add, wt, head_sha)
        proc = await asyncio.create_subprocess_exec(
            PYTHON, "-m", "pytest", "-q", "-p", "no:cacheprovider", "api", cwd=str(wt),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT, env=engine._base_env())
        out, _ = await asyncio.wait_for(proc.communicate(), timeout=120)
        text = out.decode(errors="replace")
        summary = next((l for l in reversed(text.splitlines()) if "passed" in l or "failed" in l or "error" in l), "")
        run.update(status="completed", conclusion="success" if proc.returncode == 0 else "failure",
                   completed_at=iso(now_ts()),
                   output={"title": "python -m pytest -q api", "summary": summary.strip("= "), "text": text[-6000:]})
    except Exception as exc:  # noqa: BLE001
        run.update(status="completed", conclusion="failure", completed_at=iso(now_ts()),
                   output={"title": "CI error", "summary": str(exc), "text": ""})
    finally:
        await asyncio.to_thread(gitrepo.worktree_remove, wt)
        shutil.rmtree(wt, ignore_errors=True)
        engine.note(f"CI: api-tests on {head_sha[:7]} finished: {run['conclusion']}")
        engine.save()


# ============================================================================ Simulator controls
sim = APIRouter(prefix="/sim")


@sim.get("/status")
def sim_status():
    services = []
    for s in engine.services.values():
        live = engine.deploys.get(s.live_deploy_id or "")
        services.append({
            "id": s.id, "name": s.name, "provider": s.provider, "public_url": f"http://{HOST}:{s.public_port}",
            "auto_deploy": s.auto_deploy, "serving": engine.live_port(s.id) is not None,
            "live_deploy": live.id if live else None, "live_commit": live.commit_sha if live else None,
        })
    return {
        "simulated": True, "resetting": engine.resetting, "busy": engine.busy(), "services": services,
        "scenario": engine.scenario, "traffic": engine.traffic, "activity": engine.activity[-40:],
        "scenarios": [{"id": k, "title": v["title"], "expect": v["expect"]} for k, v in scenarios.SCENARIOS.items()],
        "head": engine.last_seen_head,
    }


@sim.post("/reset", status_code=202)
async def sim_reset(wait: bool = False):
    if engine.resetting:
        return {"status": "already resetting"}
    task = asyncio.create_task(engine.reset())
    if wait:
        await task
        return {"status": "done"}
    return {"status": "started"}


@sim.post("/scenarios/{scenario_id}", status_code=202)
async def sim_scenario(scenario_id: str, sessions: int = 6):
    scenario_id = scenario_id.upper()
    problem = scenarios.precheck(engine, scenario_id)
    if problem:
        raise HTTPException(409, {"message": problem})
    asyncio.create_task(scenarios.run(engine, scenario_id, sessions=max(1, min(sessions, 20))))
    return {"status": "started", "scenario": scenario_id}


class TrafficBody(BaseModel):
    sessions: int = 3
    reason: str = "manual"


@sim.post("/traffic")
async def sim_traffic(body: TrafficBody):
    result = await traffic.run_sessions(max(1, min(body.sessions, 20)), gap_s=0.5)
    engine.traffic = {"at": iso(now_ts()), "source": body.reason, **result}
    engine.note(f"Generated traffic ({body.reason}): {result.get('passed', 0)} ok, {result.get('failed', 0)} failed")
    return {"generated": True, **result}


@sim.post("/push")
async def sim_push():
    created = await engine.check_push()
    return {"deploys": [d.id for d in created]}


@sim.get("/health")
def sim_health():
    return {"ok": True}


app.include_router(vercel)
app.include_router(render)
app.include_router(github)
app.include_router(sim)
