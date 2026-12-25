"""Unit tests for backend/jarvis/swarm/ (Features 9-13)."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

from jarvis.config import Settings
from jarvis.db import Database
from jarvis.events import EventBus, EventType, JarvisEvent
from jarvis.llm_swarm import OpenRouterSwarm
from jarvis.swarm import (
    AdversarialCritic,
    CrashDebugger,
    SwarmOrchestrator,
    SwarmWatchdog,
    VisualQALoop,
)


@pytest.fixture
def tmp_settings(tmp_path: Path) -> Settings:
    return Settings(
        db_path=tmp_path / "test_jarvis.db",
        worktrees_dir=tmp_path / "worktrees",
        forged_tools_dir=tmp_path / "forged_tools",
        openrouter_api_key="",
    )


def test_orchestrator_spawn_list_stop_cleanup(
    tmp_settings: Settings, tmp_path: Path
) -> None:
    async def _run() -> None:
        db = Database(tmp_settings.db_path)
        await db.init()
        bus = EventBus()
        events: list[JarvisEvent] = []
        bus.subscribe(EventType.SWARM_JOB_UPDATED, lambda ev: events.append(ev))

        orch = SwarmOrchestrator(tmp_settings, db, bus)
        non_git_repo = tmp_path / "no_git_repo"
        non_git_repo.mkdir()

        cmd = f'"{sys.executable}" -c "import time; time.sleep(5)"'
        jobs = await orch.spawn_agents(
            ["implement feature X"],
            repo_root=non_git_repo,
            command_template=cmd,
        )
        assert len(jobs) == 1
        job = jobs[0]
        assert job["status"] == "running"
        assert job["pid"] is not None
        assert job["worktree_fallback"] is True
        assert Path(job["worktree_path"]).is_dir()

        listed = await orch.list_jobs()
        assert len(listed) == 1

        stopped = await orch.stop_job(job["id"])
        assert stopped["ok"] is True
        assert stopped["job"]["status"] == "stopped"

        cleaned = await orch.cleanup_worktree(job["id"], repo_root=non_git_repo)
        assert cleaned["ok"] is True
        assert cleaned["job"]["status"] == "cleaned"
        assert not Path(job["worktree_path"]).exists()
        assert len(events) >= 3

        await db.close()

    asyncio.run(_run())


def test_watchdog_detects_gates_completion_and_error_loops(
    tmp_settings: Settings, tmp_path: Path
) -> None:
    async def _run() -> None:
        db = Database(tmp_settings.db_path)
        await db.init()
        bus = EventBus()
        events: list[JarvisEvent] = []
        bus.subscribe("*", lambda ev: events.append(ev))

        watchdog = SwarmWatchdog(db, bus)
        job = await db.add_swarm_job(task="run tests")
        job_id = int(job["id"])

        normal_log = tmp_path / "normal.log"
        normal_log.write_text("Starting build...\nCompiling module A\n", encoding="utf-8")
        res_normal = await watchdog.tail_and_check(job_id, normal_log)
        assert res_normal["status"] == "running"
        assert res_normal["alert_needed"] is False
        assert len(events) == 0

        perm_res = watchdog.inspect_log_lines(job_id, ["Proceed? [y/N]"])
        assert perm_res["permission_gate"] is True
        assert perm_res["status"] == "permission_gate"

        err_log = tmp_path / "err.log"
        err_log.write_text(
            "[10:00:01] ERROR: connection refused\n"
            "[10:00:02] ERROR: connection refused\n"
            "[10:00:03] ERROR: connection refused\n",
            encoding="utf-8",
        )
        res_err = await watchdog.tail_and_check(job_id, err_log)
        assert res_err["error_loop"] is True
        assert res_err["status"] == "error_loop"
        assert any(e.event_name() == EventType.ERROR.value for e in events)
        assert any(e.event_name() == EventType.SWARM_JOB_UPDATED.value for e in events)

        comp_res = watchdog.inspect_log_lines(job_id, ["All tests passed", "[DONE]"])
        assert comp_res["completed"] is True
        assert comp_res["status"] == "completed"

        await db.close()

    asyncio.run(_run())


def test_visual_qa_graceful_without_playwright(tmp_settings: Settings) -> None:
    async def _run() -> None:
        bus = EventBus()
        swarm = OpenRouterSwarm(api_key="")
        qa = VisualQALoop(tmp_settings, swarm, bus)
        result = await qa.audit_url("http://localhost:3000")
        assert "url" in result
        assert "console_errors" in result
        assert "page_errors" in result
        assert "fix_instructions" in result
        await swarm.aclose()

    asyncio.run(_run())


def test_adversarial_critic_detects_secrets_and_dangerous_calls() -> None:
    async def _run() -> None:
        bus = EventBus()
        events: list[JarvisEvent] = []
        bus.subscribe(EventType.ERROR, lambda ev: events.append(ev))
        swarm = OpenRouterSwarm(api_key="")
        critic = AdversarialCritic(swarm, bus)

        fake_diff = (
            "diff --git a/app.py b/app.py\n"
            "+AWS_KEY = 'AKIA1234567890ABCDEF'\n"
            "+subprocess.run(cmd, shell=True)\n"
            "+eval(user_input)\n"
        )
        report = await critic.audit_staged_diff(diff_text=fake_diff)
        assert report["severity"] == "critical"
        assert report["escalate_voice"] is True
        rules = {f.get("rule") for f in report["findings"]}
        assert "exposed_aws_key" in rules
        assert "subprocess_shell_true" in rules
        assert "dangerous_eval" in rules
        assert len(report["auto_patch_suggestions"]) >= 3
        assert len(events) == 1
        await swarm.aclose()

    asyncio.run(_run())


def test_crash_debugger_scan_and_analyze(tmp_path: Path) -> None:
    async def _run() -> None:
        bus = EventBus()
        swarm = OpenRouterSwarm(api_key="")
        debugger = CrashDebugger(swarm, bus)

        assert debugger.scan_log_chunk("Traceback (most recent call last):\n  File x.py") is True
        assert debugger.scan_log_chunk('HTTP/1.1" 500 Internal Server Error') is True
        assert debugger.scan_log_chunk("Unhandled Runtime Error: TypeError: x is undefined") is True
        assert debugger.scan_log_chunk("INFO: Server listening on 127.0.0.1:8765") is False

        res = await debugger.analyze_crash(
            "Traceback (most recent call last):\nZeroDivisionError: division by zero",
            repo_root=tmp_path,
            source_command="uvicorn",
        )
        assert res["detected"] is True
        assert res["source_command"] == "uvicorn"
        assert "root_cause" in res
        assert "exact_patch" in res
        await swarm.aclose()

    asyncio.run(_run())
