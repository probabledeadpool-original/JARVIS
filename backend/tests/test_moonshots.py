"""Unit tests for PROJECT J.A.R.V.I.S. moonshot modules (Features 14, 16-22)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from jarvis.config import Settings
from jarvis.db import Database
from jarvis.events import EventBus, EventType, JarvisEvent
from jarvis.llm_swarm import OpenRouterSwarm
from jarvis.memory import MemoryLayer
from jarvis.moonshots import (
    AnticipationEngine,
    ClipboardMemory,
    FocusGuardian,
    MeetingCopilot,
    OvernightSprintManager,
    PhoneContinuityHub,
    PulseWatcher,
    SkillForge,
)
from jarvis.state_machine import StateMachine


async def _make_deps(tmp_path: Path):
    settings = Settings(
        db_path=tmp_path / "test_jarvis.db",
        forged_tools_dir=tmp_path / "forged_tools",
        openrouter_api_key="",
    )
    db = Database(settings.db_path)
    await db.init()
    bus = EventBus()
    events: list[JarvisEvent] = []
    bus.subscribe("*", lambda ev: events.append(ev))
    swarm = OpenRouterSwarm(api_key="")
    memory = MemoryLayer(db=db, mem0_api_key="")
    state_machine = StateMachine(event_bus=bus)
    return settings, db, bus, events, swarm, memory, state_machine


def test_skill_forge_forge_list_execute(tmp_path: Path) -> None:
    async def _run() -> None:
        settings, db, bus, events, swarm, _, _ = await _make_deps(tmp_path)
        forge = SkillForge(settings, db, swarm, bus)

        code = (
            "async def run(x: int = 1, y: int = 2) -> dict:\n"
            "    return {'ok': True, 'sum': x + y}\n"
        )
        tool = await forge.forge_tool("Adder Tool", "Adds two numbers", code=code)
        assert tool["name"] == "adder_tool"
        assert tool["loaded"] is True
        assert (settings.forged_tools_dir / "adder_tool.py").is_file()
        assert any(e.event_name() == EventType.TOOL_FORGED.value for e in events)

        listed = await forge.list_tools()
        assert len(listed) == 1
        assert listed[0]["name"] == "adder_tool"

        exec_res = await forge.execute_tool("adder_tool", {"x": 5, "y": 7})
        assert exec_res == {"ok": True, "sum": 12}

        # Auto-generated fallback tool without explicit code
        auto_tool = await forge.forge_tool("Web Ping", "Checks target URL", target_url="https://example.com")
        assert auto_tool["name"] == "web_ping"
        auto_res = await forge.execute_tool("web_ping", {"ping": True})
        assert auto_res["ok"] is True
        assert auto_res["tool"] == "web_ping"

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_anticipation_engine(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, memory, _ = await _make_deps(tmp_path)
        engine = AnticipationEngine(db, memory, swarm, bus)

        routine = await engine.register_routine(
            title="Morning Standup Prep",
            cron_or_time="08:45",
            action_type="briefing",
            payload={"channel": "hud"},
        )
        assert routine["title"] == "Morning Standup Prep"

        await db.add_open_loop(
            source="email",
            title="Deploy hotfix",
            summary="Verify staging build",
            priority="P1",
        )
        briefings = await engine.precompute_upcoming()
        assert len(briefings) == 1
        assert briefings[0]["high_priority_loops"] == 1
        assert any(e.event_name() == EventType.ROUTINE_EXECUTED.value for e in events)
        assert len(engine.get_cached_briefings()) == 1

        memories = await memory.list_memories(user_id="anticipation")
        assert len(memories) >= 1

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_overnight_sprint_manager(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, _, _ = await _make_deps(tmp_path)
        manager = OvernightSprintManager(db, swarm, bus)

        result = await manager.start_sprint(
            goal="Implement telemetry exporter",
            max_iterations=3,
            branch="jarvis/telemetry-sprint",
        )
        assert result["status"] == "completed"
        assert result["iterations_completed"] == 3
        assert result["branch"] == "jarvis/telemetry-sprint"
        assert result["morning_summary"]
        assert result["diff_report"]
        job = await db.get_swarm_job(result["job_id"])
        assert job is not None and job["status"] == "completed"
        assert sum(1 for e in events if e.event_name() == EventType.SWARM_JOB_UPDATED.value) >= 2

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_meeting_copilot(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, _, _ = await _make_deps(tmp_path)
        copilot = MeetingCopilot(db, swarm, bus)

        started = await copilot.start_session("Architecture Sync")
        assert started["active"] is True

        chunk_res = await copilot.ingest_transcript_chunk(
            "Alice", "Action item: Vatsal will send the API spec by Friday."
        )
        assert chunk_res["session_title"] == "Architecture Sync"
        assert chunk_res["whisper"]
        assert len(chunk_res["action_items"]) == 1
        assert any(e.event_name() == EventType.OPEN_LOOP_CREATED.value for e in events)

        stopped = await copilot.stop_session()
        assert stopped["active"] is False
        assert stopped["transcript_chunks"] == 1
        assert stopped["action_items_count"] == 1

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_phone_continuity_hub(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, _, _ = await _make_deps(tmp_path)
        hub = PhoneContinuityHub(db, bus, swarm)

        noise = await hub.ingest_notification("SystemUI", "Charging", "Battery optimization active")
        assert noise["filtered_as_noise"] is True
        assert noise["accepted"] is False

        important = await hub.ingest_notification(
            "Slack", "Urgent deploy alert", "Production API latency spiked", sender="OpsBot"
        )
        assert important["accepted"] is True
        assert important["priority"] == "P1"
        assert important["open_loop"] is not None

        cam = await hub.register_rtsp_camera("rtsp://192.168.1.50:8554/live", label="CAM 2")
        assert cam["label"] == "CAM 2"

        cmd_res = await hub.handle_remote_command("list_cameras")
        assert cmd_res["ok"] is True
        assert len(cmd_res["result"]["cameras"]) == 1
        assert any(e.event_name() == EventType.OPEN_LOOP_CREATED.value for e in events)

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_focus_guardian(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, _, state_machine = await _make_deps(tmp_path)
        guardian = FocusGuardian(state_machine, bus)

        status = await guardian.set_focus_mode(True, reason="coding_sprint")
        assert status["focus_mode"] is True
        assert status["dim_hud"] is True

        assert guardian.filter_alert("P1", {"title": "Server Down"}) is True
        assert guardian.filter_alert("P3", {"title": "Newsletter"}) is False
        assert guardian.filter_alert("P2", {"title": "PR Review"}) is False

        flushed = await guardian.flush_queued_alerts()
        assert len(flushed) == 2
        assert await guardian.flush_queued_alerts() == []
        assert any(e.event_name() == EventType.SYSTEM_STATUS.value for e in events)

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_pulse_watcher(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, _, _ = await _make_deps(tmp_path)
        watcher = PulseWatcher(db, swarm, bus)

        rule_num = await watcher.add_rule("BTC Alert", "market", "BTC-USD", "> 100")
        not_triggered = await watcher.evaluate_rule(rule_num["id"], "95.5")
        assert not_triggered["triggered"] is False

        triggered = await watcher.evaluate_rule(rule_num["id"], "105.2")
        assert triggered["triggered"] is True
        assert triggered["brief"]
        assert any(e.event_name() == EventType.PULSE_TRIGGERED.value for e in events)

        rule_str = await watcher.add_rule("Release Feed", "rss", "python.org", "contains:3.13")
        str_res = await watcher.evaluate_rule(rule_str["id"], "Python 3.13.2 released")
        assert str_res["triggered"] is True

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())


def test_clipboard_memory(tmp_path: Path) -> None:
    async def _run() -> None:
        _, db, bus, events, swarm, _, _ = await _make_deps(tmp_path)
        clip = ClipboardMemory(db, bus)

        url_item = await clip.capture_item("https://fastapi.tiangolo.com")
        assert url_item["kind"] == "url"

        trace_item = await clip.capture_item(
            'Traceback (most recent call last):\n  File "app.py", line 10, in <module>\nValueError: bad input'
        )
        assert trace_item["kind"] == "error_trace"

        code_item = await clip.capture_item("async def hello():\n    return 'world'")
        assert code_item["kind"] == "code"

        text_item = await clip.capture_item("Buy coffee beans tomorrow")
        assert text_item["kind"] == "text"

        hits = await clip.search("fastapi")
        assert len(hits) == 1
        assert hits[0]["kind"] == "url"
        assert sum(1 for e in events if e.event_name() == EventType.CLIPBOARD_CAPTURED.value) == 4

        # poll_once should return None or dict cleanly without crashing
        _ = await clip.poll_once()

        await swarm.aclose()
        await db.close()

    asyncio.run(_run())
