"""Unit tests for PhonePushConnector, ConnectorHub, and PulseWatcher polling."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from jarvis.config import Settings
from jarvis.connectors import ConnectorHub
from jarvis.connectors.phone_push import PhonePushConnector
from jarvis.db import Database
from jarvis.events import EventBus, EventType, JarvisEvent
from jarvis.moonshots.pulse_watcher import PulseWatcher


class _StubSwarm:
    """Minimal stub for OpenRouterSwarm used by PulseWatcher tests."""

    async def chat(
        self, tier: str, messages: list[dict[str, str]], **_: Any
    ) -> Any:
        class _Resp:
            content = "Alert threshold reached."

        return _Resp()


def test_send_ntfy_with_actions_and_validation() -> None:
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "method": request.method,
                "url": str(request.url),
                "json": json.loads(request.content.decode("utf-8")),
            }
        )
        return httpx.Response(200, json={"id": "msg_123", "topic": "jarvis-alerts"})

    async def run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        connector = PhonePushConnector(client=client)
        try:
            actions = [
                {
                    "action": "view",
                    "label": "Open HUD",
                    "url": "https://example.com/hud",
                }
            ]
            res = await connector.send_ntfy(
                topic="jarvis-alerts",
                message="Build succeeded",
                title="CI Status",
                priority=4,
                actions=actions,
            )
            assert res["id"] == "msg_123"
            assert len(captured) == 1
            assert captured[0]["method"] == "POST"
            assert captured[0]["url"] == "https://ntfy.sh/"
            assert captured[0]["json"] == {
                "topic": "jarvis-alerts",
                "message": "Build succeeded",
                "title": "CI Status",
                "priority": 4,
                "actions": actions,
            }

            with pytest.raises(ValueError):
                await connector.send_ntfy(
                    topic="jarvis-alerts",
                    message="bad",
                    base_url="http://169.254.169.254",
                )
            with pytest.raises(ValueError):
                await connector.send_ntfy(topic="   ", message="empty topic")
        finally:
            await client.aclose()

    asyncio.run(run())


def test_telegram_send_and_poll() -> None:
    requests_seen: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests_seen.append((request.method, str(request.url)))
        if request.url.path.endswith("/sendMessage"):
            body = json.loads(request.content.decode("utf-8"))
            assert body == {"chat_id": 999, "text": "Ping from JARVIS"}
            return httpx.Response(200, json={"ok": True, "result": {"message_id": 7}})
        if request.url.path.endswith("/getUpdates"):
            assert request.url.params["offset"] == "10"
            assert request.url.params["timeout"] == "5"
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "result": [
                        {"update_id": 10, "message": {"text": "/status"}},
                    ],
                },
            )
        return httpx.Response(404)

    async def run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        connector = PhonePushConnector(client=client)
        try:
            sent = await connector.send_telegram(
                chat_id=999,
                text="Ping from JARVIS",
                bot_token="test-token-123",
            )
            assert sent["ok"] is True
            assert sent["result"]["message_id"] == 7

            updates = await connector.poll_telegram(
                offset=10,
                timeout=5,
                bot_token="test-token-123",
            )
            assert len(updates) == 1
            assert updates[0]["message"]["text"] == "/status"
            assert len(requests_seen) == 2

            with pytest.raises(ValueError):
                await connector.send_telegram(chat_id=1, text="no token", bot_token="")
        finally:
            await client.aclose()

    asyncio.run(run())


def test_send_gotify() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://gotify.local/message"
        assert request.headers["X-Gotify-Key"] == "app-secret-key"
        body = json.loads(request.content.decode("utf-8"))
        assert body == {
            "title": "Server Alert",
            "message": "CPU > 90%",
            "priority": 8,
        }
        return httpx.Response(200, json={"id": 42})

    async def run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        connector = PhonePushConnector(client=client)
        try:
            res = await connector.send_gotify(
                base_url="https://gotify.local/",
                app_token="app-secret-key",
                title="Server Alert",
                message="CPU > 90%",
                priority=8,
            )
            assert res["id"] == 42

            with pytest.raises(ValueError):
                await connector.send_gotify(
                    base_url="https://gotify.local",
                    app_token="",
                    title="t",
                    message="m",
                )
        finally:
            await client.aclose()

    asyncio.run(run())


def test_phone_camera_urls_and_snapshot() -> None:
    fake_jpeg = b"\xff\xd8\xff\xe0FAKEJPEG"

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "http://192.168.1.50:8080/shot.jpg"
        return httpx.Response(200, content=fake_jpeg)

    async def run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        connector = PhonePushConnector(client=client)
        try:
            ipw = connector.build_phone_camera_urls("192.168.1.50")
            assert ipw["port"] == 8080
            assert ipw["mjpeg_url"] == "http://192.168.1.50:8080/video"
            assert ipw["snapshot_url"] == "http://192.168.1.50:8080/shot.jpg"
            assert ipw["rtsp_url"] == "rtsp://192.168.1.50:8080/h264_ulaw.sdp"

            droid = connector.build_phone_camera_urls("192.168.1.50", app="droidcam")
            assert droid["port"] == 4747
            assert droid["mjpeg_url"] == "http://192.168.1.50:4747/video"
            assert droid["snapshot_url"] == "http://192.168.1.50:4747/cam/1/frame.jpg"
            assert droid["rtsp_url"] == "rtsp://192.168.1.50:4747/mjpegfeed"

            with pytest.raises(ValueError):
                connector.build_phone_camera_urls("192.168.1.50", app="unknown_app")

            snap = await connector.grab_ip_webcam_snapshot("192.168.1.50")
            assert snap == fake_jpeg
        finally:
            await client.aclose()

    asyncio.run(run())


def test_connector_hub_status_and_aclose() -> None:
    async def run() -> None:
        hub = ConnectorHub(settings=Settings())
        st = await hub.status()
        assert "phone_push" in st
        assert st["phone_push"]["available"] is True
        assert "search" in st
        assert "productivity" in st
        assert "markets" in st
        await hub.aclose()
        assert hub.phone_push._client.is_closed is True

    asyncio.run(run())


def test_pulse_watcher_poll_all_rules(tmp_path: Path) -> None:
    async def run() -> None:
        db = Database(tmp_path / "pulse.db")
        await db.init()
        bus = EventBus()
        events: list[JarvisEvent] = []
        bus.subscribe("*", events.append)

        rule_hit = await db.add_pulse_rule(
            name="BTC Spike",
            kind="crypto",
            target="BTC-USD",
            condition="> 90000",
            enabled=True,
        )
        rule_miss = await db.add_pulse_rule(
            name="ETH Dip",
            kind="crypto",
            target="ETH-USD",
            condition="< 1000",
            enabled=True,
        )
        rule_disabled = await db.add_pulse_rule(
            name="Disabled Rule",
            kind="crypto",
            target="SOL-USD",
            condition="> 1",
            enabled=False,
        )

        async def fake_fetcher(rule: dict[str, Any]) -> str:
            prices = {"BTC-USD": "95000", "ETH-USD": "3200", "SOL-USD": "200"}
            return prices[rule["target"]]

        watcher = PulseWatcher(db, _StubSwarm(), bus, fetcher=fake_fetcher)
        results = await watcher.poll_all_rules()

        by_id = {r["rule_id"]: r for r in results}
        assert rule_hit["id"] in by_id
        assert rule_miss["id"] in by_id
        assert rule_disabled["id"] not in by_id
        assert by_id[rule_hit["id"]]["triggered"] is True
        assert by_id[rule_miss["id"]]["triggered"] is False

        updated = await db.get_pulse_rule(rule_hit["id"])
        assert updated is not None
        assert updated["last_value"] == "95000"
        assert any(e.event_name() == EventType.PULSE_TRIGGERED.value for e in events)
        await db.close()

    asyncio.run(run())
