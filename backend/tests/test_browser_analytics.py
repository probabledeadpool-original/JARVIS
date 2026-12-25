"""Tests for Features 5, 6, 7, 8: Chrome CDP, TriageEngine, Extension, ScoreTrendEngine."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from jarvis.analytics import ScoreTrendEngine
from jarvis.browser import ChromeExtensionBridge, ChromeTakeoverAgent, TriageEngine
from jarvis.config import Settings
from jarvis.db import Database
from jarvis.events import ConnectionManager, EventBus, EventType, JarvisEvent
from jarvis.llm_swarm import OpenRouterSwarm
from jarvis.memory import MemoryLayer


def test_chrome_takeover_unavailable_cdp_reports_actionable_error() -> None:
    async def _run() -> None:
        bus = EventBus()
        events: list[JarvisEvent] = []
        bus.subscribe("*", events.append)

        settings = Settings(chrome_cdp_url="http://127.0.0.1:59999", openrouter_api_key="")
        swarm = OpenRouterSwarm(api_key="")
        try:
            agent = ChromeTakeoverAgent(settings=settings, event_bus=bus, swarm=swarm)
            tabs = await agent.list_tabs()
            assert tabs == []

            open_res = await agent.open_url("https://example.com")
            assert open_res["status"] == "cdp_unavailable"
            assert "9222" in open_res["error"]

            task_res = await agent.run_task("Check my inbox", max_steps=3)
            assert task_res["status"] == "cdp_unavailable"
            assert "--remote-debugging-port=9222" in task_res["error"]
            assert any(e.type == EventType.ERROR for e in events)
        finally:
            await swarm.aclose()

    asyncio.run(_run())


def test_triage_engine_filters_noise_and_creates_open_loops(tmp_path: Path) -> None:
    async def _run() -> None:
        db = Database(tmp_path / "triage.db")
        await db.init()
        memory = MemoryLayer(db=db, mem0_api_key="")
        bus = EventBus()
        swarm = OpenRouterSwarm(api_key="")

        emitted: list[JarvisEvent] = []
        bus.subscribe(EventType.OPEN_LOOP_CREATED, emitted.append)

        try:
            engine = TriageEngine(db=db, swarm=swarm, event_bus=bus, memory=memory)
            payload = {
                "source": "gmail",
                "messages": [
                    {
                        "sender": "security@example.com",
                        "subject": "Your OTP verification code",
                        "text": "Your one-time password is 482910. Do not share it.",
                    },
                    {
                        "sender": "newsletter@digest.io",
                        "subject": "Weekly Tech Digest",
                        "text": "Top stories this week. Click here to unsubscribe.",
                    },
                    {
                        "sender": "alice@company.com",
                        "subject": "URGENT: Production down - need signoff today",
                        "text": "Please reply ASAP with approval before 5 PM today.",
                    },
                    {
                        "sender": "bob@company.com",
                        "subject": "Architecture doc review",
                        "text": "Can you review the PR tomorrow before standup?",
                    },
                ],
            }
            created = await engine.ingest_extension_messages(payload)
            assert len(created) == 2
            assert len(emitted) == 2

            priorities = {item["sender"]: item["priority"] for item in created}
            assert priorities["alice@company.com"] == "P1"
            assert priorities["bob@company.com"] == "P2"

            p1_events = [e for e in emitted if e.payload.get("priority") == "P1"]
            p2_events = [e for e in emitted if e.payload.get("priority") == "P2"]
            assert p1_events[0].payload["interrupt"] is True
            assert p2_events[0].payload["interrupt"] is False

            await memory.add_memory("Alice is the on-call lead for production deployments.")
            briefing = await engine.generate_wakeup_briefing(limit=5)
            assert briefing["open_loop_count"] == 2
            assert briefing["p1_count"] == 1
            assert "open loops" in briefing["briefing"].lower()
        finally:
            await swarm.aclose()
            await db.close()

    asyncio.run(_run())


def test_score_trend_engine_logs_and_analyzes(tmp_path: Path) -> None:
    async def _run() -> None:
        db = Database(tmp_path / "analytics.db")
        await db.init()
        memory = MemoryLayer(db=db, mem0_api_key="")
        bus = EventBus()
        swarm = OpenRouterSwarm(api_key="")

        logged_events: list[JarvisEvent] = []
        bus.subscribe(EventType.METRIC_LOGGED, logged_events.append)

        try:
            engine = ScoreTrendEngine(db=db, memory=memory, swarm=swarm, event_bus=bus)
            m1 = await engine.log_score(
                category="fitness",
                name="bench_press",
                value=80.0,
                unit="kg",
                notes="Felt strong after 8h sleep",
            )
            m2 = await engine.log_score(
                category="fitness",
                name="bench_press",
                value=85.0,
                unit="kg",
                notes="New PR with clean form",
            )
            assert m1["memory_stored"] is True
            assert m2["memory_stored"] is True
            assert len(logged_events) == 2

            report = await engine.analyze_trends(category="fitness", name="bench_press")
            stats = report["stats"]
            assert stats["count"] == 2
            assert stats["latest"] == 85.0
            assert stats["previous"] == 80.0
            assert stats["delta"] == 5.0
            assert stats["pct_change"] == 6.25
            assert stats["average"] == 82.5
            assert stats["min"] == 80.0
            assert stats["max"] == 85.0
            assert stats["direction"] == "up"
            assert len(report["memory_context"]) >= 1
            assert report["insight"]
        finally:
            await swarm.aclose()
            await db.close()

    asyncio.run(_run())


def test_extension_manifest_and_scripts_present() -> None:
    ext_dir = BACKEND_ROOT / "extension"
    manifest_path = ext_dir / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["manifest_version"] == 3
    assert "https://mail.google.com/*" in manifest["host_permissions"]
    assert "https://web.whatsapp.com/*" in manifest["host_permissions"]
    assert "https://discord.com/*" in manifest["host_permissions"]
    assert "https://app.slack.com/*" in manifest["host_permissions"]
    assert "https://*/*" in manifest["host_permissions"]
    assert "http://*/*" in manifest["host_permissions"]
    assert "activeTab" in manifest["permissions"]
    assert "scripting" in manifest["permissions"]
    assert (ext_dir / "background.js").is_file()
    assert (ext_dir / "content.js").is_file()


def test_chrome_takeover_get_status_unavailable_and_connected(monkeypatch) -> None:
    async def _run() -> None:
        settings = Settings(chrome_cdp_url="http://127.0.0.1:59999", openrouter_api_key="")
        swarm = OpenRouterSwarm(api_key="")
        try:
            agent = ChromeTakeoverAgent(settings=settings, swarm=swarm)
            down = await agent.get_status()
            assert down["connected"] is False
            assert down["status"] == "cdp_unavailable"
            assert down["tab_count"] == 0
            assert "9222" in down["error"]

            async def _fake_probe() -> dict[str, str]:
                return {
                    "Browser": "Chrome/136.0.0.0",
                    "Protocol-Version": "1.3",
                    "User-Agent": "Mozilla/5.0",
                }

            async def _fake_list_tabs(include_all: bool = False) -> list[dict[str, str]]:
                return [
                    {"id": "1", "title": "Inbox", "url": "https://mail.google.com", "type": "page"}
                ]

            monkeypatch.setattr(agent, "_probe_cdp", _fake_probe)
            monkeypatch.setattr(agent, "list_tabs", _fake_list_tabs)
            up = await agent.get_status()
            assert up["connected"] is True
            assert up["status"] == "connected"
            assert up["browser"] == "Chrome/136.0.0.0"
            assert up["tab_count"] == 1
            assert up["tabs"][0]["title"] == "Inbox"
        finally:
            await swarm.aclose()

    asyncio.run(_run())


def test_chrome_extension_bridge_send_and_resolve() -> None:
    class _FakeExtensionWS:
        def __init__(self) -> None:
            self.sent: list[dict] = []

        async def send_text(self, text: str) -> None:
            self.sent.append(json.loads(text))

    async def _run() -> None:
        cm = ConnectionManager()
        bridge = ChromeExtensionBridge()

        # No extension connected
        no_client = await bridge.send_command(cm, "list_tabs")
        assert no_client["ok"] is False
        assert "No Chrome extension connected" in no_client["error"]

        ws = _FakeExtensionWS()
        await cm.connect("extension", ws)

        async def _dispatch_and_resolve() -> dict:
            task = asyncio.create_task(
                bridge.send_command(cm, "open_tab", {"url": "https://example.com"}, timeout=2.0)
            )
            await asyncio.sleep(0.02)
            assert len(ws.sent) == 1
            cmd = ws.sent[0]
            assert cmd["type"] == "command"
            assert cmd["action"] == "open_tab"
            resolved = bridge.resolve_command(
                {
                    "type": "command_result",
                    "id": cmd["id"],
                    "ok": True,
                    "result": {"id": 42, "url": "https://example.com"},
                }
            )
            assert resolved is True
            return await task

        res = await _dispatch_and_resolve()
        assert res["ok"] is True
        assert res["result"]["id"] == 42
        assert bridge.pending_commands == {}

        # Timeout case
        timed_out = await bridge.send_command(cm, "list_tabs", timeout=0.05)
        assert timed_out["ok"] is False
        assert "timed out" in timed_out["error"]
        assert bridge.pending_commands == {}

    asyncio.run(_run())
