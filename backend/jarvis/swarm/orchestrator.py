"""Feature 9: Voice-to-Swarm Orchestrator with isolated git worktree execution."""

from __future__ import annotations

import asyncio
import logging
import os
import shlex
import shutil
import signal
import string
import subprocess
import uuid
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT, Settings
from ..db import Database
from ..events import EventBus, EventType, JarvisEvent

logger = logging.getLogger(__name__)


def _build_exec_args(
    command_template: str,
    task: str,
    worktree_path: Path,
    branch: str,
    job_id: int,
) -> list[str]:
    """Parse command_template safely into argv without invoking a shell."""
    tokens = shlex.split(command_template)
    if not tokens:
        raise ValueError("command_template must contain an executable.")
    mapping = {
        "task": task,
        "worktree": str(worktree_path),
        "branch": branch,
        "job_id": str(job_id),
    }
    resolved: list[str] = []
    for tok in tokens:
        rendered = string.Template(tok).safe_substitute(mapping)
        for key, val in mapping.items():
            rendered = rendered.replace(f"{{{key}}}", val)
        resolved.append(rendered)
    return resolved


def _run_git(args: list[str], cwd: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=False,
    )


class SwarmOrchestrator:
    """Spawns, tracks, stops, and cleans up isolated coding-agent swarm jobs."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        event_bus: EventBus,
    ) -> None:
        self.settings = settings
        self.db = db
        self.event_bus = event_bus
        self._processes: dict[int, asyncio.subprocess.Process] = {}

    async def _publish_job_event(
        self, job: dict[str, Any], action: str
    ) -> None:
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SWARM_JOB_UPDATED,
                source="swarm_orchestrator",
                payload={"action": action, "job": job},
            )
        )

    async def spawn_agents(
        self,
        tasks: list[str],
        repo_root: Path | None = None,
        command_template: str | None = None,
    ) -> list[dict[str, Any]]:
        """Create isolated git worktrees, register swarm jobs, and optionally launch processes."""
        root = Path(repo_root) if repo_root is not None else REPO_ROOT
        worktrees_dir = self.settings.worktrees_dir
        await asyncio.to_thread(worktrees_dir.mkdir, parents=True, exist_ok=True)

        spawned: list[dict[str, Any]] = []
        for task in tasks:
            agent_id = uuid.uuid4().hex[:8]
            branch = f"jarvis-agent-{agent_id}"
            worktree_path = worktrees_dir / branch

            git_res = await asyncio.to_thread(
                _run_git,
                ["worktree", "add", "-b", branch, str(worktree_path)],
                root,
            )

            worktree_fallback = False
            last_error = ""
            if git_res.returncode != 0:
                worktree_fallback = True
                last_error = (git_res.stderr or git_res.stdout or "git worktree failed").strip()
                logger.warning(
                    "git worktree add failed for %s (%s); using isolated directory fallback.",
                    branch,
                    last_error,
                )
                await asyncio.to_thread(worktree_path.mkdir, parents=True, exist_ok=True)

            job = await self.db.add_swarm_job(
                task=task,
                branch=branch,
                worktree_path=str(worktree_path),
                status="pending",
                pid=None,
                last_error=last_error if worktree_fallback else "",
            )
            job_id = int(job["id"])

            if command_template:
                argv = _build_exec_args(
                    command_template=command_template,
                    task=task,
                    worktree_path=worktree_path,
                    branch=branch,
                    job_id=job_id,
                )
                log_path = worktree_path / f"jarvis-agent-{job_id}.log"
                log_fh = await asyncio.to_thread(open, log_path, "ab")
                try:
                    proc = await asyncio.create_subprocess_exec(
                        argv[0],
                        *argv[1:],
                        cwd=str(worktree_path),
                        stdout=log_fh,
                        stderr=subprocess.STDOUT,
                    )
                finally:
                    await asyncio.to_thread(log_fh.close)

                self._processes[job_id] = proc
                updated = await self.db.update_swarm_job(
                    job_id,
                    status="running",
                    pid=proc.pid,
                )
                if updated is not None:
                    job = updated

            job_out = dict(job)
            job_out["worktree_fallback"] = worktree_fallback
            await self._publish_job_event(job_out, action="spawned")
            spawned.append(job_out)

        return spawned

    async def list_jobs(
        self, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        """List swarm jobs, syncing any finished tracked subprocesses."""
        for job_id, proc in list(self._processes.items()):
            if proc.returncode is not None:
                final_status = "completed" if proc.returncode == 0 else "failed"
                err_msg = "" if proc.returncode == 0 else f"exited with code {proc.returncode}"
                await self.db.update_swarm_job(
                    job_id,
                    status=final_status,
                    last_error=err_msg,
                )
                self._processes.pop(job_id, None)
        return await self.db.list_swarm_jobs(status=status, limit=limit)

    async def stop_job(self, job_id: int) -> dict[str, Any]:
        """Terminate a running swarm job process and mark it stopped."""
        job = await self.db.get_swarm_job(job_id)
        if job is None:
            return {"ok": False, "error": "job_not_found", "job_id": job_id}

        proc = self._processes.pop(job_id, None)
        if proc is not None and proc.returncode is None:
            proc.terminate()
            try:
                await asyncio.wait_for(proc.wait(), timeout=3.0)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.wait()
        elif job.get("pid"):
            try:
                os.kill(int(job["pid"]), signal.SIGTERM)
            except OSError:
                pass

        updated = await self.db.update_swarm_job(job_id, status="stopped")
        result_job = updated or job
        await self._publish_job_event(result_job, action="stopped")
        return {"ok": True, "job": result_job}

    async def stop_all(self) -> list[dict[str, Any]]:
        """Terminate all tracked running swarm job processes."""
        results: list[dict[str, Any]] = []
        for job_id in list(self._processes.keys()):
            results.append(await self.stop_job(job_id))
        return results

    async def cleanup_worktree(
        self, job_id: int, repo_root: Path | None = None
    ) -> dict[str, Any]:
        """Remove a job's git worktree directory and branch, updating status to cleaned."""
        job = await self.db.get_swarm_job(job_id)
        if job is None:
            return {"ok": False, "error": "job_not_found", "job_id": job_id}

        if job_id in self._processes:
            await self.stop_job(job_id)

        root = Path(repo_root) if repo_root is not None else REPO_ROOT
        wt_raw = job.get("worktree_path") or ""
        if wt_raw:
            wt_path = Path(wt_raw)
            await asyncio.to_thread(
                _run_git,
                ["worktree", "remove", "--force", str(wt_path)],
                root,
            )
            if wt_path.exists():
                await asyncio.to_thread(shutil.rmtree, wt_path, True)

        branch = job.get("branch") or ""
        if branch:
            await asyncio.to_thread(_run_git, ["branch", "-D", branch], root)

        updated = await self.db.update_swarm_job(job_id, status="cleaned")
        result_job = updated or job
        await self._publish_job_event(result_job, action="cleaned")
        return {"ok": True, "job": result_job}
