"""End-to-end API and WebSocket tests for PROJECT J.A.R.V.I.S. main.py."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from jarvis.config import Settings
from jarvis.main import create_app


def _make_client(
    tmp_path: Path, api_token: str = "", enable_hotkey: bool = False
) -> TestClient:
    settings = Settings(
        db_path=tmp_path / "test_jarvis.db",
        forged_tools_dir=tmp_path / "forged_tools",
        worktrees_dir=tmp_path / "worktrees",
        openrouter_api_key="",
        mem0_api_key="",
        serpapi_api_key="",
        api_token=api_token,
        enable_hotkey=enable_hotkey,
    )
    app = create_app(settings=settings)
    return TestClient(app)


def test_health_and_state_transitions(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        resp = client.get("/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["db_ok"] is True
        assert body["state"] == "IDLE"
        assert "services" in body

        # Transition to WATCHDOG
        resp = client.post("/api/state", json={"state": "WATCHDOG", "reason": "night_guard"})
        assert resp.status_code == 200
        assert resp.json()["state"] == "WATCHDOG"
        assert resp.json()["last_reason"] == "night_guard"

        # GET /api/state reflects transition
        state_resp = client.get("/api/state")
        assert state_resp.status_code == 200
        assert state_resp.json()["state"] == "WATCHDOG"

        # Hard Mute (Instant Vanish)
        mute_resp = client.post("/api/mute", json={"reason": "privacy_test"})
        assert mute_resp.status_code == 200
        assert mute_resp.json()["state"] == "MUTED"

        # Wake returns ACTIVE + 10s briefing
        wake_resp = client.post("/api/wake", json={"reason": "hey_jarvis"})
        assert wake_resp.status_code == 200
        wake_data = wake_resp.json()
        assert wake_data["state"] == "ACTIVE"
        assert "briefing" in wake_data
        assert "briefing" in wake_data["briefing"]


def test_chat_endpoint_with_memory(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        mem_resp = client.post(
            "/api/memory",
            json={"text": "User prefers concise dark-mode HUD briefings", "user_id": "vatsal"},
        )
        assert mem_resp.status_code == 200

        chat_resp = client.post(
            "/api/chat",
            json={
                "message": "Summarize my HUD briefings preference",
                "tier": "master",
                "include_memory": True,
                "user_id": "vatsal",
            },
        )
        assert chat_resp.status_code == 200
        data = chat_resp.json()
        assert data["tier"] == "master"
        assert data["memory_used"] >= 1
        assert data["content"]


def test_metrics_and_trends(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        r1 = client.post(
            "/api/metrics",
            json={
                "category": "fitness",
                "name": "bench_press",
                "value": 80.0,
                "unit": "kg",
                "notes": "Felt solid",
            },
        )
        assert r1.status_code == 200
        assert r1.json()["memory_stored"] is True

        r2 = client.post(
            "/api/metrics",
            json={
                "category": "fitness",
                "name": "bench_press",
                "value": 85.0,
                "unit": "kg",
                "notes": "New PR",
            },
        )
        assert r2.status_code == 200

        list_resp = client.get("/api/metrics", params={"category": "fitness"})
        assert list_resp.status_code == 200
        assert len(list_resp.json()["items"]) == 2

        trends_resp = client.get(
            "/api/metrics/trends",
            params={"category": "fitness", "name": "bench_press"},
        )
        assert trends_resp.status_code == 200
        trends = trends_resp.json()
        assert trends["stats"]["count"] == 2
        assert trends["stats"]["direction"] == "up"
        assert trends["stats"]["delta"] == 5.0


def test_open_loops_and_briefing(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        create_resp = client.post(
            "/api/open-loops",
            json={
                "source": "gmail",
                "sender": "dean@bits.edu",
                "title": "Submit lab report today",
                "summary": "Deadline is 5 PM today",
                "priority": "P1",
            },
        )
        assert create_resp.status_code == 200
        loop_id = create_resp.json()["id"]

        list_resp = client.get("/api/open-loops", params={"status": "open"})
        assert list_resp.status_code == 200
        assert len(list_resp.json()["items"]) == 1

        briefing_resp = client.get("/api/briefing")
        assert briefing_resp.status_code == 200
        briefing = briefing_resp.json()
        assert briefing["open_loop_count"] == 1
        assert briefing["p1_count"] == 1

        patch_resp = client.patch(f"/api/open-loops/{loop_id}", json={"status": "done"})
        assert patch_resp.status_code == 200
        assert patch_resp.json()["status"] == "done"


def test_skill_forge_and_execute(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        code = (
            "async def run(x: int = 1, y: int = 2) -> dict:\n"
            "    return {'ok': True, 'sum': x + y}\n"
        )
        forge_resp = client.post(
            "/api/tools/forge",
            json={
                "name": "adder_tool",
                "description": "Adds two numbers",
                "code": code,
            },
        )
        assert forge_resp.status_code == 200
        assert forge_resp.json()["loaded"] is True

        exec_resp = client.post(
            "/api/tools/adder_tool/execute",
            json={"params": {"x": 10, "y": 32}},
        )
        assert exec_resp.status_code == 200
        assert exec_resp.json() == {"ok": True, "sum": 42}


def test_clipboard_focus_pulse_and_phone(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # Clipboard
        clip_resp = client.post(
            "/api/clipboard",
            json={"content": "https://openrouter.ai/docs", "tags": ["docs"]},
        )
        assert clip_resp.status_code == 200
        assert clip_resp.json()["kind"] == "url"

        search_resp = client.get("/api/clipboard/search", params={"q": "openrouter"})
        assert search_resp.status_code == 200
        assert len(search_resp.json()["items"]) == 1

        # Focus Guardian
        focus_on = client.post("/api/focus", json={"active": True, "reason": "coding"})
        assert focus_on.status_code == 200
        assert focus_on.json()["focus_mode"] is True

        flush_resp = client.post("/api/focus/flush")
        assert flush_resp.status_code == 200
        assert flush_resp.json()["count"] == 0

        # Pulse Watcher
        rule_resp = client.post(
            "/api/pulse/rules",
            json={
                "name": "BTC Spike",
                "kind": "price",
                "target": "BTC-USD",
                "condition": "> 90000",
            },
        )
        assert rule_resp.status_code == 200
        rule_id = rule_resp.json()["id"]

        rules_list = client.get("/api/pulse/rules")
        assert rules_list.status_code == 200
        assert len(rules_list.json()["rules"]) == 1

        eval_resp = client.post(
            "/api/pulse/evaluate",
            json={"rule_id": rule_id, "current_value": "95000"},
        )
        assert eval_resp.status_code == 200
        assert eval_resp.json()["triggered"] is True

        # Phone Notify
        phone_resp = client.post(
            "/api/phone/notify",
            json={
                "app_name": "WhatsApp",
                "title": "Urgent server alert",
                "body": "Production down on node-2",
                "sender": "Ops",
            },
        )
        assert phone_resp.status_code == 200
        phone_data = phone_resp.json()
        assert phone_data["accepted"] is True
        assert phone_data["priority"] == "P1"


def test_websocket_hud_and_extension(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        with client.websocket_connect("/ws/hud") as ws_hud:
            snapshot = ws_hud.receive_json()
            assert snapshot["type"] == "state_snapshot"
            assert snapshot["state"] == "IDLE"

            ws_hud.send_json({"type": "ping"})
            pong = ws_hud.receive_json()
            assert pong["type"] == "pong"

        with client.websocket_connect("/ws/extension") as ws_ext:
            ws_ext.send_json(
                {
                    "source": "slack",
                    "messages": [
                        {
                            "sender": "Alice",
                            "subject": "PR Review",
                            "text": "Urgent: please review PR #42 today",
                        },
                        {
                            "sender": "noreply@service.com",
                            "subject": "Your OTP",
                            "text": "Your verification code is 123456",
                        },
                    ],
                }
            )
            ext_ack = ws_ext.receive_json()
            assert ext_ack["ok"] is True
            assert ext_ack["created_count"] == 1
            assert ext_ack["open_loops"][0]["priority"] == "P1"


def test_skill_forge_rejects_unsafe_ast_and_runs_sync_in_thread(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        unsafe_snippets = [
            "import os\ndef run(**kwargs):\n    return {'ok': True}\n",
            "from subprocess import Popen\ndef run(**kwargs):\n    return {'ok': True}\n",
            "def run(**kwargs):\n    return {'val': eval('1+1')}\n",
            "def run(**kwargs):\n    return {'val': open('secret.txt').read()}\n",
            "def run(**kwargs):\n    return {'val': ''.__class__.__subclasses__()}\n",
        ]
        for idx, code in enumerate(unsafe_snippets):
            resp = client.post(
                "/api/tools/forge",
                json={"name": f"bad_tool_{idx}", "description": "bad", "code": code},
            )
            assert resp.status_code == 400

        sync_code = (
            "def run(x: int = 1) -> dict:\n"
            "    return {'ok': True, 'val': x + 1}\n"
        )
        ok_resp = client.post(
            "/api/tools/forge",
            json={"name": "sync_inc", "description": "sync", "code": sync_code},
        )
        assert ok_resp.status_code == 200
        exec_resp = client.post("/api/tools/sync_inc/execute", json={"params": {"x": 41}})
        assert exec_resp.status_code == 200
        assert exec_resp.json() == {"ok": True, "val": 42}


def test_open_loop_validation_and_url_validation(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        bad_prio = client.post(
            "/api/open-loops",
            json={"source": "slack", "title": "Test", "priority": "P9"},
        )
        assert bad_prio.status_code == 422

        good = client.post(
            "/api/open-loops",
            json={"source": "slack", "title": "Valid", "priority": "P2"},
        )
        assert good.status_code == 200
        loop_id = good.json()["id"]

        bad_status = client.patch(
            f"/api/open-loops/{loop_id}",
            json={"status": "bogus"},
        )
        assert bad_status.status_code == 422

        bad_browser = client.post(
            "/api/browser/open",
            json={"url": "file:///etc/passwd"},
        )
        assert bad_browser.status_code == 400

        bad_rtsp = client.post(
            "/api/phone/camera",
            json={"rtsp_url": "http://192.168.1.50/cam", "label": "CAM 2"},
        )
        assert bad_rtsp.status_code == 400


def test_api_token_auth_http_and_ws(tmp_path: Path) -> None:
    with _make_client(tmp_path, api_token="secret-token") as client:
        assert client.get("/health").status_code == 200

        unauth = client.post("/api/mute", json={"reason": "test"})
        assert unauth.status_code == 401

        auth_hdr = client.post(
            "/api/mute",
            json={"reason": "test"},
            headers={"X-Jarvis-Token": "secret-token"},
        )
        assert auth_hdr.status_code == 200

        auth_bearer = client.post(
            "/api/wake",
            json={"reason": "test"},
            headers={"Authorization": "Bearer secret-token"},
        )
        assert auth_bearer.status_code == 200

        import pytest

        with pytest.raises(Exception):
            with client.websocket_connect("/ws/hud"):
                pass

        with client.websocket_connect("/ws/hud?token=secret-token") as ws_hud:
            snap = ws_hud.receive_json()
            assert snap["type"] == "state_snapshot"


def test_connectors_os_browser_and_pulse_poll_endpoints(tmp_path: Path, monkeypatch) -> None:
    from jarvis.os_control import OSActionResult, OSIntent

    with _make_client(tmp_path) as client:
        # 1. /api/connectors/status
        conn_resp = client.get("/api/connectors/status")
        assert conn_resp.status_code == 200
        conn_data = conn_resp.json()
        for key in ("search", "productivity", "markets", "phone_push"):
            assert key in conn_data
            assert conn_data[key]["available"] is True

        # 2. /api/os/status
        os_status_resp = client.get("/api/os/status")
        assert os_status_resp.status_code == 200
        os_status_data = os_status_resp.json()
        assert "battery" in os_status_data
        assert "volume" in os_status_data
        assert "brightness" in os_status_data
        assert "window_count" in os_status_data

        # 3. /api/os/command
        rt = client.app.state.jarvis

        async def _fake_route_and_execute(text: str) -> OSActionResult:
            return OSActionResult(
                success=True,
                action="set_volume",
                message=f"Executed: {text}",
                data={"level": 40},
                intent=OSIntent(action="set_volume", value=40, source="regex"),
            )

        monkeypatch.setattr(rt.os_control, "route_and_execute", _fake_route_and_execute)
        os_cmd_resp = client.post("/api/os/command", json={"text": "set volume to 40"})
        assert os_cmd_resp.status_code == 200
        os_cmd_data = os_cmd_resp.json()
        assert os_cmd_data["success"] is True
        assert os_cmd_data["action"] == "set_volume"
        assert os_cmd_data["data"]["level"] == 40

        # 4. /api/browser/status
        browser_resp = client.get("/api/browser/status")
        assert browser_resp.status_code == 200
        browser_data = browser_resp.json()
        assert isinstance(browser_data, dict)
        assert "cdp_url" in browser_data

        # 5. /api/pulse/poll
        rule_resp = client.post(
            "/api/pulse/rules",
            json={
                "name": "BTC Alert",
                "kind": "crypto",
                "target": "BTCUSDT",
                "condition": "> 95000",
            },
        )
        assert rule_resp.status_code == 200

        async def _fake_fetcher(kind: str, target: str) -> str:
            assert kind == "crypto"
            assert target == "BTCUSDT"
            return "96500"

        monkeypatch.setattr(rt.pulse_watcher, "fetcher", _fake_fetcher)
        poll_resp = client.post("/api/pulse/poll")
        assert poll_resp.status_code == 200
        poll_data = poll_resp.json()
        assert poll_data["count"] == 1
        assert poll_data["results"][0]["triggered"] is True
        assert poll_data["results"][0]["current_value"] == "96500"
