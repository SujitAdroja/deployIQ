"""The simulated deployment platform.

Deploys are real: each one checks out a commit into a git worktree, builds it, starts a real
process on a private port, captures its stdout/stderr, runs a health check and only then
switches the public proxy port to it. A failed health check leaves the previous deploy serving.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import shutil
import socket
import string
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import httpx

from . import gitrepo, shopgen
from .config import (DEPLOYIQ_URL, HOST, INSTANCE_PORT_END, INSTANCE_PORT_START, PYTHON, REPO, SHOP_API_PORT,
                     SHOP_WEB_PORT, SIM_DIR, STATE_FILE, WORKTREES, REPO_OWNER, REPO_NAME)

log = logging.getLogger("sim.engine")

TERMINAL = {"live", "superseded", "failed_build", "failed_start", "cancelled"}
HEALTH_TIMEOUT_S = 20.0
OWNER_ID = "tea-sim0trailhead01"


def now_ts() -> float:
    return time.time()


def iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def rand_id(prefix: str, n: int, alphabet: str = string.ascii_lowercase + string.digits) -> str:
    return prefix + "".join(random.choice(alphabet) for _ in range(n))


@dataclass
class Service:
    id: str
    provider: str          # "vercel" or "render"
    name: str
    root_dir: str          # "web" or "api"
    kind: str              # "static" or "python"
    public_port: int
    env: dict
    auto_deploy: bool = True
    live_deploy_id: str | None = None
    created_at: float = field(default_factory=now_ts)
    updated_at: float = field(default_factory=now_ts)


@dataclass
class Deploy:
    id: str
    service_id: str
    commit_sha: str
    commit_message: str
    author_name: str
    trigger: str           # new_commit, rollback, manual
    status: str = "queued"  # queued building deploying live superseded failed_build failed_start cancelled
    created_at: float = field(default_factory=now_ts)
    building_at: float | None = None
    finished_at: float | None = None
    updated_at: float = field(default_factory=now_ts)
    worktree: str | None = None
    instance: str | None = None
    port: int | None = None
    pid: int | None = None
    rollback_of: str | None = None
    error: str | None = None


def service_defs() -> list[Service]:
    return [
        Service(
            id="prj_trailheadweb01", provider="vercel", name="shop-web", root_dir="web", kind="static",
            public_port=SHOP_WEB_PORT,
            env={"SHOP_API_URL": f"http://{HOST}:{SHOP_API_PORT}", "ANALYTICS_WRITE_KEY": "awk_sim_9f8e7d6c5b4a3f2e"},
        ),
        Service(
            id="srv-trailheadapi01", provider="render", name="shop-api", root_dir="api", kind="python",
            public_port=SHOP_API_PORT,
            env={
                "SHOP_WEB_ORIGIN": f"http://{HOST}:{SHOP_WEB_PORT}",
                "LOG_LEVEL": "info",
                "DATABASE_URL": "postgres://shop:hunter2-sim-only@db.internal:5432/shop",
                "PAYMENTS_SECRET_KEY": "sk_test_sim_51Hx9QeLzOnlyForTheSimulator",
            },
        ),
    ]


class Engine:
    def __init__(self) -> None:
        self.services: dict[str, Service] = {}
        self.deploys: dict[str, Deploy] = {}
        self.logs: list[dict] = []
        self.prs: list[dict] = []
        self.check_runs: list[dict] = []
        self.last_seen_head: str | None = None
        self.procs: dict[str, asyncio.subprocess.Process] = {}
        self.readers: dict[str, list[asyncio.Task]] = {}
        self.tasks: dict[str, asyncio.Task] = {}
        self.locks: dict[str, asyncio.Lock] = {}
        self.push_lock = asyncio.Lock()
        self.reset_lock = asyncio.Lock()
        self.activity: list[dict] = []   # human-readable simulator activity for the demo page
        self.scenario: dict | None = None
        self.traffic: dict | None = None
        self.resetting = False
        self._log_seq = 0
        self._used_ports: set[int] = set()
        self._watch_task: asyncio.Task | None = None

    # ------------------------------------------------------------------ persistence
    def save(self) -> None:
        SIM_DIR.mkdir(parents=True, exist_ok=True)
        data = {
            "services": [asdict(s) for s in self.services.values()],
            "deploys": [asdict(d) for d in self.deploys.values()],
            "logs": self.logs[-6000:],
            "prs": self.prs,
            "check_runs": self.check_runs,
            "last_seen_head": self.last_seen_head,
            "log_seq": self._log_seq,
        }
        tmp = STATE_FILE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(STATE_FILE)

    def load(self) -> bool:
        if not STATE_FILE.exists() or not REPO.exists():
            return False
        data = json.loads(STATE_FILE.read_text())
        self.services = {s["id"]: Service(**s) for s in data["services"]}
        self.deploys = {d["id"]: Deploy(**d) for d in data["deploys"]}
        self.logs = data["logs"]
        self.prs = data.get("prs", [])
        self.check_runs = data.get("check_runs", [])
        self.last_seen_head = data.get("last_seen_head")
        self._log_seq = data.get("log_seq", len(self.logs))
        return True

    def note(self, text: str) -> None:
        self.activity.append({"at": iso(now_ts()), "text": text})
        self.activity = self.activity[-200:]
        log.info(text)

    # ------------------------------------------------------------------ lifecycle
    async def startup(self) -> None:
        if self.load():
            self._kill_stale_pids()
            for d in self.deploys.values():
                if d.status in {"queued", "building", "deploying"}:
                    d.status, d.error = "cancelled", "simulator restarted during deploy"
            for svc in self.services.values():
                if svc.live_deploy_id and svc.live_deploy_id in self.deploys:
                    dep = self.deploys[svc.live_deploy_id]
                    self.add_log(dep, "app", "info", "==> Simulator restarted; restarting instance")
                    ok = await self._start_instance(dep)
                    if not ok:
                        self.add_log(dep, "app", "error", "==> Instance failed to restart")
            self.save()
            self.note("Simulator state loaded from disk")
        else:
            await self.reset()
        self._watch_task = asyncio.create_task(self._watch_loop())

    async def shutdown(self) -> None:
        if self._watch_task:
            self._watch_task.cancel()
        for dep_id in list(self.procs):
            await self._stop_instance(dep_id)
        self.save()

    def _kill_stale_pids(self) -> None:
        """Kill instance processes left over from a previous simulator run, but only if their
        command line points into our own worktrees directory."""
        for d in self.deploys.values():
            if not d.pid:
                continue
            try:
                cmdline = Path(f"/proc/{d.pid}/cmdline").read_bytes().decode(errors="ignore")
                cwd = os.readlink(f"/proc/{d.pid}/cwd")
            except OSError:
                continue
            if str(WORKTREES) in cwd or str(WORKTREES) in cmdline:
                try:
                    os.kill(d.pid, 15)
                except OSError:
                    pass
            d.pid = None

    async def reset(self) -> None:
        async with self.reset_lock:
            self.resetting = True
            try:
                self.note("Reset: stopping all instances")
                for task in list(self.tasks.values()):
                    task.cancel()
                self.tasks.clear()
                for dep_id in list(self.procs):
                    await self._stop_instance(dep_id)
                if STATE_FILE.exists():
                    self._load_pids_only()
                    self._kill_stale_pids()
                self.services, self.deploys, self.logs = {}, {}, []
                self.prs, self.check_runs = [], []
                self._used_ports.clear()
                self.scenario = None
                self.traffic = None
                if WORKTREES.exists():
                    shutil.rmtree(WORKTREES, ignore_errors=True)
                self.note("Reset: rebuilding sample repo from shop-template")
                await asyncio.to_thread(shopgen.build_repo)
                WORKTREES.mkdir(parents=True, exist_ok=True)
                for svc in service_defs():
                    self.services[svc.id] = svc
                self.last_seen_head = gitrepo.rev_parse("main")
                self.save()
                # Real history: deploy the last two commits that touched each service, oldest first.
                async def bootstrap(svc: Service) -> None:
                    shas = [c["sha"] for c in gitrepo.log("main", max_count=2, path=svc.root_dir)]
                    for sha in reversed(shas):
                        dep = self.create_deploy(svc, sha, trigger="new_commit")
                        await self.run_deploy(dep)
                await asyncio.gather(*(bootstrap(s) for s in self.services.values()))
                self.note("Reset complete: shop is healthy")
            finally:
                self.resetting = False
                self.save()

    def _load_pids_only(self) -> None:
        try:
            data = json.loads(STATE_FILE.read_text())
            self.deploys = {d["id"]: Deploy(**d) for d in data["deploys"]}
        except (OSError, ValueError, TypeError):
            self.deploys = {}

    # ------------------------------------------------------------------ logs
    def add_log(self, dep: Deploy, typ: str, level: str, message: str) -> None:
        self._log_seq += 1
        self.logs.append({
            "seq": self._log_seq, "ts": now_ts(), "service_id": dep.service_id, "deploy_id": dep.id,
            "instance": dep.instance or f"{dep.service_id}-build", "type": typ, "level": level,
            "message": message.rstrip("\n"),
        })
        if len(self.logs) > 8000:
            self.logs = self.logs[-6000:]

    # ------------------------------------------------------------------ deploys
    def lock(self, service_id: str) -> asyncio.Lock:
        return self.locks.setdefault(service_id, asyncio.Lock())

    def create_deploy(self, svc: Service, sha: str, trigger: str, rollback_of: str | None = None) -> Deploy:
        info = gitrepo.commit_info(sha) or {"message": "", "author": {"name": ""}}
        if svc.provider == "vercel":
            dep_id = rand_id("dpl_", 24, string.ascii_letters + string.digits)
        else:
            dep_id = rand_id("dep-", 20)
        dep = Deploy(id=dep_id, service_id=svc.id, commit_sha=sha, commit_message=info["message"],
                     author_name=info["author"]["name"], trigger=trigger, rollback_of=rollback_of)
        self.deploys[dep.id] = dep
        self.note(f"{svc.name}: deploy {dep.id} queued for {sha[:7]} ({trigger})")
        self.save()
        return dep

    def spawn_deploy(self, dep: Deploy, reuse_from: Deploy | None = None) -> asyncio.Task:
        task = asyncio.create_task(self.run_deploy(dep, reuse_from))
        self.tasks[dep.id] = task
        task.add_done_callback(lambda _t, i=dep.id: self.tasks.pop(i, None))
        return task

    def _set(self, dep: Deploy, status: str, error: str | None = None) -> None:
        dep.status = status
        dep.updated_at = now_ts()
        if error:
            dep.error = error
        if status in TERMINAL and dep.finished_at is None:
            dep.finished_at = now_ts()
        self.save()

    async def run_deploy(self, dep: Deploy, reuse_from: Deploy | None = None) -> None:
        svc = self.services[dep.service_id]
        async with self.lock(svc.id):
            if dep.status == "cancelled":
                return
            dep.building_at = now_ts()
            self._set(dep, "building")
            try:
                if reuse_from and reuse_from.worktree and Path(reuse_from.worktree).exists():
                    dep.worktree = reuse_from.worktree
                    self.add_log(dep, "build", "info",
                                 f"==> Rolling back: reusing build from deploy {reuse_from.id} (commit {reuse_from.commit_sha[:7]})")
                else:
                    await self._checkout(dep, svc)
                    if not await self._build(dep, svc):
                        self.add_log(dep, "build", "error", "==> Build failed")
                        self._set(dep, "failed_build", "build failed")
                        self.note(f"{svc.name}: deploy {dep.id} build failed")
                        return
                self._set(dep, "deploying")
                if not await self._start_instance(dep):
                    self._set(dep, "failed_start", dep.error or "health check failed")
                    prev = self.deploys.get(svc.live_deploy_id or "")
                    if prev:
                        self.add_log(dep, "app", "error",
                                     f"==> Deploy failed. Previous deploy {prev.id} ({prev.commit_sha[:7]}) keeps serving traffic.")
                    self.note(f"{svc.name}: deploy {dep.id} failed its health check; previous version keeps serving")
                    return
                await self._promote(dep, svc)
            except asyncio.CancelledError:
                self._set(dep, "cancelled", "cancelled")
                await self._stop_instance(dep.id)
                raise
            except Exception as exc:  # noqa: BLE001 - record any unexpected failure on the deploy
                log.exception("deploy crashed")
                self.add_log(dep, "build", "error", f"==> Internal simulator error: {exc}")
                self._set(dep, "failed_build", str(exc))

    async def _checkout(self, dep: Deploy, svc: Service) -> None:
        path = WORKTREES / dep.id
        self.add_log(dep, "build", "info", f"==> Cloning from https://github.com/{REPO_OWNER}/{REPO_NAME}")
        await asyncio.to_thread(gitrepo.worktree_add, path, dep.commit_sha)
        dep.worktree = str(path)
        first_line = dep.commit_message.splitlines()[0] if dep.commit_message else ""
        self.add_log(dep, "build", "info", f"==> Checking out commit {dep.commit_sha} in branch main: {first_line}")

    async def _run_logged(self, dep: Deploy, cmd: list[str], cwd: Path, typ: str = "build") -> int:
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(cwd), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
            env=self._base_env())
        assert proc.stdout
        async for raw in proc.stdout:
            line = raw.decode(errors="replace")
            self.add_log(dep, typ, "error" if "Error" in line else "info", line)
        return await proc.wait()

    async def _build(self, dep: Deploy, svc: Service) -> bool:
        wt = Path(dep.worktree or "")
        if svc.kind == "python":
            self.add_log(dep, "build", "info", "==> Using Python from the simulator's local environment "
                                               "(simulated: dependencies are not reinstalled per deploy)")
            self.add_log(dep, "build", "info", "==> Running build command 'python -m compileall -q api'...")
            code = await self._run_logged(dep, [PYTHON, "-m", "compileall", "-q", "api"], wt)
            if code != 0:
                return False
            self.add_log(dep, "build", "info", "==> Build successful")
            return True
        # Static site: copy web/ to an output folder and write config.js for this release.
        self.add_log(dep, "build", "info", "Running \"vercel build\" (simulated: static copy of web/)")
        out = wt / ".vercel-output"
        out.mkdir(exist_ok=True)
        for f in sorted((wt / svc.root_dir).iterdir()):
            if f.is_file():
                shutil.copy2(f, out / f.name)
                self.add_log(dep, "build", "info", f"  copied {f.name} ({f.stat().st_size} B)")
        config = {
            "apiBase": svc.env.get("SHOP_API_URL"), "release": dep.commit_sha,
            "service": svc.name, "deployiqUrl": DEPLOYIQ_URL,
        }
        (out / "config.js").write_text("window.SHOP_CONFIG = " + json.dumps(config) + ";\n")
        self.add_log(dep, "build", "info", "  wrote config.js")
        self.add_log(dep, "build", "info", "Build Completed in .vercel-output")
        return True

    def _base_env(self) -> dict:
        keep = {k: v for k, v in os.environ.items() if k in {"PATH", "HOME", "LANG", "LC_ALL", "TMPDIR"}}
        keep["PYTHONUNBUFFERED"] = "1"
        keep["PYTHONDONTWRITEBYTECODE"] = "1"
        return keep

    def _alloc_port(self) -> int:
        for port in range(INSTANCE_PORT_START, INSTANCE_PORT_END):
            if port in self._used_ports:
                continue
            with socket.socket() as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind((HOST, port))
                except OSError:
                    continue
            self._used_ports.add(port)
            return port
        raise RuntimeError("no free instance port")

    async def _start_instance(self, dep: Deploy) -> bool:
        svc = self.services[dep.service_id]
        wt = Path(dep.worktree or "")
        port = self._alloc_port()
        dep.port = port
        dep.instance = f"{svc.id}-{dep.id[-5:]}"
        env = {**self._base_env(), **svc.env, "PORT": str(port)}
        if svc.kind == "python":
            cmd = [PYTHON, "-m", "uvicorn", "app:app", "--host", HOST, "--port", str(port)]
            cwd = wt / svc.root_dir
            health_url = f"http://{HOST}:{port}/health"
            self.add_log(dep, "app", "info", f"==> Running 'uvicorn app:app --port {port}'")
        else:
            cmd = [PYTHON, "-m", "http.server", str(port), "--bind", HOST, "--directory", str(wt / ".vercel-output")]
            cwd = wt
            health_url = f"http://{HOST}:{port}/index.html"
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(cwd), env=env, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            start_new_session=True)
        dep.pid = proc.pid
        self.procs[dep.id] = proc
        self.readers[dep.id] = [
            asyncio.create_task(self._pump(dep, proc.stdout, "info")),
            asyncio.create_task(self._pump(dep, proc.stderr, "info")),
        ]
        self.save()
        deadline = time.monotonic() + HEALTH_TIMEOUT_S
        async with httpx.AsyncClient(timeout=1.0) as client:
            while time.monotonic() < deadline:
                if proc.returncode is not None:
                    break
                try:
                    res = await client.get(health_url)
                    if res.status_code == 200:
                        self.add_log(dep, "app", "info", f"==> Health check passed ({health_url.rsplit(str(port), 1)[-1]} returned 200)")
                        return True
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(0.3)
        if proc.returncode is not None:
            await asyncio.wait(self.readers.get(dep.id, []), timeout=2)
            self.add_log(dep, "app", "error", f"==> Exited with status {proc.returncode}")
            dep.error = f"process exited with status {proc.returncode}"
        else:
            self.add_log(dep, "app", "error", f"==> Health check timed out after {HEALTH_TIMEOUT_S:.0f}s")
            dep.error = "health check timed out"
        await self._stop_instance(dep.id)
        return False

    async def _pump(self, dep: Deploy, stream, level: str) -> None:
        async for raw in stream:
            line = raw.decode(errors="replace").rstrip("\n")
            lvl = "error" if any(k in line for k in ("Traceback", "Error", "ERROR", "Exception")) else level
            self.add_log(dep, "app", lvl, line)

    async def _stop_instance(self, dep_id: str) -> None:
        proc = self.procs.pop(dep_id, None)
        dep = self.deploys.get(dep_id)
        if proc and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), 3)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        for t in self.readers.pop(dep_id, []):
            t.cancel()
        if dep:
            if dep.port:
                self._used_ports.discard(dep.port)
            dep.pid = None

    async def _promote(self, dep: Deploy, svc: Service) -> None:
        prev_id = svc.live_deploy_id
        svc.live_deploy_id = dep.id
        svc.updated_at = now_ts()
        self._set(dep, "live")
        self.add_log(dep, "app", "info", "==> Your service is live")
        self.note(f"{svc.name}: deploy {dep.id} ({dep.commit_sha[:7]}) is live")
        if prev_id and prev_id != dep.id and prev_id in self.deploys:
            prev = self.deploys[prev_id]
            prev.status = "superseded"
            prev.updated_at = now_ts()
            await self._stop_instance(prev_id)
        self.save()

    # ------------------------------------------------------------------ provider actions
    async def render_rollback(self, svc: Service, target_id: str) -> Deploy:
        target = self.deploys.get(target_id)
        if not target or target.service_id != svc.id:
            raise KeyError("deploy not found for this service")
        if target.status not in {"live", "superseded"}:
            raise ValueError("can only roll back to a deploy that was live")
        dep = self.create_deploy(svc, target.commit_sha, trigger="rollback", rollback_of=target.id)
        self.spawn_deploy(dep, reuse_from=target)
        # Mirrors Render: a rollback does not turn off auto-deploy.
        return dep

    async def vercel_rollback(self, svc: Service, target_id: str) -> None:
        """Vercel-style instant rollback: point production back at an older deployment."""
        target = self.deploys.get(target_id)
        if not target or target.service_id != svc.id or target.status not in {"live", "superseded"}:
            raise ValueError("deployment is not a rollback candidate")
        async with self.lock(svc.id):
            if not await self._start_instance(target):
                raise RuntimeError("target deployment failed its health check")
            await self._promote(target, svc)
            # Mirrors Vercel: after an instant rollback new deployments are not promoted automatically.
            svc.auto_deploy = False
            self.save()

    async def manual_deploy(self, svc: Service, commit: str | None = None) -> Deploy:
        sha = commit or gitrepo.last_commit_touching(None, "main", svc.root_dir) or gitrepo.rev_parse("main")
        dep = self.create_deploy(svc, sha, trigger="manual")
        self.spawn_deploy(dep)
        return dep

    # ------------------------------------------------------------------ auto-deploy
    async def _watch_loop(self) -> None:
        while True:
            await asyncio.sleep(2)
            try:
                await self.check_push()
            except Exception:  # noqa: BLE001
                log.exception("auto-deploy check failed")

    async def check_push(self) -> list[Deploy]:
        if self.resetting:
            return []
        async with self.push_lock:
            head = gitrepo.rev_parse("main")
            if not head or head == self.last_seen_head:
                return []
            old, self.last_seen_head = self.last_seen_head, head
            changed = gitrepo.changed_paths(old, head) if old else []
            created = []
            for svc in self.services.values():
                if not any(p.startswith(svc.root_dir + "/") for p in changed):
                    continue
                if not svc.auto_deploy:
                    self.note(f"{svc.name}: new commit on main, auto-deploy is off; not deploying")
                    continue
                sha = gitrepo.last_commit_touching(old, head, svc.root_dir) or head
                dep = self.create_deploy(svc, sha, trigger="new_commit")
                self.spawn_deploy(dep)
                created.append(dep)
            self.save()
            return created

    # ------------------------------------------------------------------ helpers
    def live_port(self, service_id: str) -> int | None:
        svc = self.services.get(service_id)
        if not svc or not svc.live_deploy_id:
            return None
        dep = self.deploys.get(svc.live_deploy_id)
        return dep.port if dep and dep.id in self.procs else None

    def service_by_port(self, port: int) -> Service | None:
        return next((s for s in self.services.values() if s.public_port == port), None)

    def deploys_for(self, service_id: str) -> list[Deploy]:
        return sorted((d for d in self.deploys.values() if d.service_id == service_id),
                      key=lambda d: d.created_at, reverse=True)

    def busy(self) -> bool:
        return any(d.status in {"queued", "building", "deploying"} for d in self.deploys.values())
