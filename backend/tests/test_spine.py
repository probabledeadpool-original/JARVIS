"""Unit tests for PROJECT J.A.R.V.I.S. Phase 1 Spine."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from jarvis.config import SWARM_MODELS, Settings, get_settings, reset_settings_cache
from jarvis.db import Database
from jarvis.events import ConnectionManager, EventBus, EventType, JarvisEvent
from jarvis.llm_swarm import OpenRouterSwarm
from jarvis.memory import MemoryLayer
from jarvis.state_machine import JarvisState, StateMachine


class _FakeWebSocket:
    def __init__(self) -> None:
        self.accepted = False
        self.closed = False
        self.close_args: tuple[Any, ...] = ()
        self.sent_texts: list[str] = []

    async def accept(self) -> None:
        self.accepted = True

    async def send_text(self, text: str) -> None:
        self.sent_texts.append(text)

    async def close(self, code: int = 1000, reason: str = "") -> None:
        self.closed = True
        self.close_args = (code, reason)


def test_config_and_swarm_models(monkeypatch: Any) -> None:
    reset_settings_cache()
    monkeypatch.setenv("JARVIS_PORT", "9001")
    monkeypatch.setenv("JARVIS_CAMERA_SOURCES", "0, rtsp://10.0.0.2/stream")
    settings = get_settings()

    assert isinstance(settings, Settings)
    assert settings.port == 9001
    assert settings.camera_sources == [0, "rtsp://10.0.0.2/stream"]
    assert SWARM_MODELS["master"] == [
        "z-ai/glm-5.3:free",
        "nvidia/nemotron-3-ultra-550b-a5b:free",
    ]
    assert SWARM_MODELS["triage"][-1] == "openrouter/free"
    assert SWARM_MODELS["embed"] == ["nvidia/nemotron-3.5-embed-8b"]
    reset_settings_cache()


def test_event_bus_and_connection_manager() -> None:
    async def _run() -> None:
        mgr = ConnectionManager()
        bus = EventBus(connection_manager=mgr)
        hud_ws = _FakeWebSocket()
        ext_ws = _FakeWebSocket()
        await mgr.connect("hud", hud_ws)
        await mgr.connect("extension", ext_ws)
        assert mgr.connection_count() == 2

        received_specific: list[JarvisEvent] = []
        received_star: list[JarvisEvent] = []

        bus.subscribe(EventType.METRIC_LOGGED, lambda ev: received_specific.append(ev))

        async def _star_cb(ev: JarvisEvent) -> None:
            received_star.append(ev)

        bus.subscribe("*", _star_cb)

        event = JarvisEvent(
            type=EventType.METRIC_LOGGED,
            source="test",
            payload={"name": "heart_rate", "value": 72},
        )
        await bus.publish(event)

        assert len(received_specific) == 1
        assert len(received_star) == 1
        assert len(hud_ws.sent_texts) == 1
        assert json.loads(hud_ws.sent_texts[0])["payload"]["value"] == 72
        assert len(ext_ws.sent_texts) == 0

        await mgr.close_all(reason="test_mute")
        assert hud_ws.closed and ext_ws.closed
        assert mgr.connection_count() == 0

    asyncio.run(_run())


def test_state_machine_hard_mute_and_wake() -> None:
    async def _run() -> None:
        mgr = ConnectionManager()
        bus = EventBus(connection_manager=mgr)
        ws = _FakeWebSocket()
        await mgr.connect("hud", ws)

        sm = StateMachine(event_bus=bus)
        assert sm.state == JarvisState.IDLE

        flags = {"muted": False, "woken": False}

        async def _on_mute() -> None:
            flags["muted"] = True

        def _on_wake() -> None:
            flags["woken"] = True

        sm.register_mute_hook(_on_mute)
        sm.register_wake_hook(_on_wake)

        await sm.wake(reason="hey_jarvis")
        assert sm.state == JarvisState.ACTIVE
        assert flags["woken"] is True

        await sm.hard_mute(reason="ctrl_shift_m")
        assert sm.state == JarvisState.MUTED
        assert sm.is_muted is True
        assert flags["muted"] is True
        assert ws.closed is True
        assert mgr.connection_count() == 0
        # Verify HARD_MUTE event was delivered to /ws/hud BEFORE close_all() disconnected it
        sent_types = [json.loads(msg)["type"] for msg in ws.sent_texts]
        assert EventType.HARD_MUTE.value in sent_types

    asyncio.run(_run())


def test_database_wal_and_all_tables_crud(tmp_path: Path) -> None:
    async def _run() -> None:
        db = Database(tmp_path / "test_jarvis.db")
        await db.init()

        wal_rows = await db.execute("PRAGMA journal_mode;")
        assert wal_rows[0]["journal_mode"].lower() == "wal"

        # 1. metrics
        m = await db.add_metric("fitness", "steps", 8500, unit="count", notes="morning")
        assert (await db.get_metric(m["id"]))["name"] == "steps"
        assert len(await db.list_metrics("fitness")) == 1
        assert await db.delete_metric(m["id"]) is True

        # 2. open_loops
        loop = await db.add_open_loop(
            source="gmail", title="Reply to Prof", sender="prof@bits.edu", priority="P1"
        )
        updated_loop = await db.update_open_loop(loop["id"], status="done")
        assert updated_loop["status"] == "done"
        assert len(await db.list_open_loops(status="done")) == 1
        assert await db.delete_open_loop(loop["id"]) is True

        # 3. anomaly_events
        anom = await db.add_anomaly_event(0, "person", 0.94, "Desk visitor")
        assert (await db.get_anomaly_event(anom["id"]))["label"] == "person"
        assert len(await db.list_anomaly_events()) == 1
        assert await db.delete_anomaly_event(anom["id"]) is True

        # 4. swarm_jobs
        job = await db.add_swarm_job("Refactor auth", branch="swarm/auth", status="running")
        job_u = await db.update_swarm_job(job["id"], status="completed")
        assert job_u["status"] == "completed"
        assert len(await db.list_swarm_jobs("completed")) == 1
        assert await db.delete_swarm_job(job["id"]) is True

        # 5. clipboard_history
        clip = await db.add_clipboard_item("https://example.com", kind="url", tags=["ref"])
        assert (await db.get_clipboard_item(clip["id"]))["kind"] == "url"
        assert len(await db.list_clipboard_history()) == 1
        assert await db.delete_clipboard_item(clip["id"]) is True

        # 6. pulse_rules
        rule = await db.add_pulse_rule("BTC Watch", "crypto", "BTCUSDT", "> 100000")
        rule_u = await db.update_pulse_rule(rule["id"], enabled=False, last_value="95000")
        assert rule_u["enabled"] == 0
        assert len(await db.list_pulse_rules(enabled_only=True)) == 0
        assert await db.delete_pulse_rule(rule["id"]) is True

        # 7. forged_tools
        tool = await db.add_forged_tool("ping_host", "backend/forged_tools/ping_host.py", "Ping")
        tool_u = await db.update_forged_tool(tool["id"], description="Ping ICMP")
        assert tool_u["description"] == "Ping ICMP"
        assert len(await db.list_forged_tools()) == 1
        assert await db.delete_forged_tool(tool["id"]) is True

        # 8. routines
        routine = await db.add_routine("Morning Brief", "08:00", "briefing", {"voice": True})
        routine_u = await db.update_routine(routine["id"], last_run_at="2026-12-25T08:00:00Z")
        assert routine_u["last_run_at"] == "2026-12-25T08:00:00Z"
        assert len(await db.list_routines()) == 1
        assert await db.delete_routine(routine["id"]) is True

        await db.close()

    asyncio.run(_run())


def test_memory_layer_sqlite_fallback(tmp_path: Path) -> None:
    async def _run() -> None:
        db = Database(tmp_path / "mem.db")
        mem = MemoryLayer(db=db, mem0_api_key="")
        assert mem.backend_mode == "sqlite"

        await mem.add_memory("Vatsal prefers dark mode HUD", user_id="vatsal", metadata={"topic": "ui"})
        await mem.add_memory("Exam on Digital Design is Friday", user_id="vatsal")

        hits = await mem.search_memory("dark mode", user_id="vatsal", limit=3)
        assert len(hits) >= 1
        assert "dark mode" in hits[0]["text"].lower()
        await db.close()

    asyncio.run(_run())


def test_llm_swarm_fallback_and_offline() -> None:
    async def _run() -> None:
        # 1. Offline synthesis when API key is missing
        async with OpenRouterSwarm(api_key="") as swarm:
            resp = await swarm.chat("master", [{"role": "user", "content": "Status report"}])
            assert resp.fallback is True
            assert "local/master-fallback" == resp.model

            vecs = await swarm.embed(["hello world", "jarvis"])
            assert len(vecs) == 2
            assert len(vecs[0]) == 64

            stt = await swarm.transcribe_audio(b"RIFF....")
            assert stt["fallback"] is True
            tts = await swarm.synthesize_speech("All systems nominal.")
            assert tts["fallback"] is True

        # 2. Automatic fallback from 429 -> second model in SWARM_MODELS["master"]
        calls: list[str] = []

        def _handler(request: httpx.Request) -> httpx.Response:
            body = json.loads(request.content.decode("utf-8"))
            calls.append(body["model"])
            if len(calls) == 1:
                return httpx.Response(429, json={"error": "rate_limited"})
            return httpx.Response(
                200,
                json={
                    "model": body["model"],
                    "choices": [{"message": {"content": "Swarm fallback succeeded"}}],
                    "usage": {"total_tokens": 12},
                },
            )

        transport = httpx.MockTransport(_handler)
        async with httpx.AsyncClient(transport=transport) as mock_client:
            swarm = OpenRouterSwarm(api_key="test-key", client=mock_client)
            resp = await swarm.chat(
                "master",
                [{"role": "user", "content": "Analyze"}],
                images=["ZmFrZV9pbWFnZQ=="],
            )
            assert resp.fallback is False
            assert resp.content == "Swarm fallback succeeded"
            assert calls == SWARM_MODELS["master"]

    asyncio.run(_run())


def test_validate_url_security() -> None:
    import pytest
    from jarvis.config import validate_url

    assert validate_url("http://localhost:3000") == "http://localhost:3000"
    assert validate_url("https://example.com/a?b=1") == "https://example.com/a?b=1"
    assert (
        validate_url("rtsp://192.168.1.50:554/stream", allowed_schemes=("rtsp", "rtsps"))
        == "rtsp://192.168.1.50:554/stream"
    )

    for bad in (
        "",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://169.254.169.254/latest/meta-data",
        "http://example.com/with space",
        "http://",
    ):
        with pytest.raises(ValueError):
            validate_url(bad)
