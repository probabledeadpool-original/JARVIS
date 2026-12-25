"""Unit tests for backend/jarvis/os_control/ (fast, mocked, non-disruptive)."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Ensure backend/ is importable when running from repo root
_BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from jarvis.events import EventBus, EventType, JarvisEvent
from jarvis.os_control import OSActionResult, OSControlService, OSIntent, ScreenOperator
from jarvis.os_control.app_launcher import AppEntry, AppLauncher, normalize_app_query
from jarvis.os_control.intent_router import OSIntentRouter
from jarvis.os_control.system_controls import SystemControls
from jarvis.os_control.window_manager import WindowManager
from jarvis.state_machine import StateMachine


# ---------------------------------------------------------------------------
# Intent Router Tests (Stage 1 Regex + Stage 2 LLM Fallback)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("utterance", "expected_action", "expected_target", "expected_value"),
    [
        ("open calculator app", "launch_app", "calculator", None),
        ("launch Spotify", "launch_app", "spotify", None),
        ("switch to vscode", "focus_window", "vscode", None),
        ("focus chrome", "focus_window", "chrome", None),
        ("set volume to 40", "set_volume", None, 40),
        ("volume up", "volume_up", None, None),
        ("volume down", "volume_down", None, None),
        ("mute audio", "mute_audio", None, True),
        ("unmute audio", "mute_audio", None, False),
        ("media pause", "media_play_pause", None, None),
        ("next track", "media_next", None, None),
        ("previous track", "media_prev", None, None),
        ("set brightness to 75", "set_brightness", None, 75),
        ("lock screen", "lock_screen", None, None),
        ("minimize all", "minimize_all", None, None),
        ("take a screenshot", "take_screenshot", None, None),
        ("battery", "battery_status", None, None),
        ("next desktop", "virtual_desktop_next", None, None),
        ("previous desktop", "virtual_desktop_prev", None, None),
        ("minimize notepad", "minimize_window", "notepad", None),
        ("maximize vscode", "maximize_window", "vscode", None),
        ("close notepad", "close_window", "notepad", None),
    ],
)
def test_regex_intent_routing(
    utterance: str,
    expected_action: str,
    expected_target: str | None,
    expected_value: int | str | bool | None,
) -> None:
    router = OSIntentRouter()
    intent = router.route_regex(utterance)
    assert intent is not None
    assert intent.action == expected_action
    assert intent.target == expected_target
    assert intent.value == expected_value
    assert intent.source == "regex"


def test_llm_fallback_routing() -> None:
    mock_swarm = MagicMock()
    mock_swarm.chat = AsyncMock(
        return_value=SimpleNamespace(
            content=json.dumps(
                {
                    "action": "set_volume",
                    "target": None,
                    "value": 25,
                    "confidence": 0.92,
                }
            )
        )
    )
    router = OSIntentRouter(swarm=mock_swarm)
    intent = asyncio.run(
        router.route("could you make the sound a bit quieter around 25 percent")
    )
    assert intent.action == "set_volume"
    assert intent.value == 25
    assert intent.source == "llm"
    assert intent.confidence == pytest.approx(0.92)
    mock_swarm.chat.assert_awaited_once()


# ---------------------------------------------------------------------------
# App Launcher & Fuzzy Matching Tests
# ---------------------------------------------------------------------------


def test_normalize_app_query() -> None:
    assert normalize_app_query("open calculator app") == "calculator"
    assert normalize_app_query("  launch the spotify application ") == "spotify"


def test_fuzzy_app_matching_and_safe_launch() -> None:
    launcher = AppLauncher()
    with (
        patch.object(launcher, "_scan_start_menu", return_value={}),
        patch.object(launcher, "_scan_uwp_apps", return_value=({}, set())),
    ):
        assert launcher.resolve_app("calc").target == "calc.exe"
        assert launcher.resolve_app("calcuator").target == "calc.exe"
        assert launcher.resolve_app("spotfy").target == "spotify"

        with patch("jarvis.os_control.app_launcher.subprocess.Popen") as mock_popen:
            res = launcher.launch_app("open calculator app")
            assert res["success"] is True
            mock_popen.assert_called_once()
            args, kwargs = mock_popen.call_args
            assert kwargs.get("shell", False) is False
            assert "calc.exe" in args[0][0].lower()


def test_start_menu_and_uwp_discovery_allowlist(tmp_path: Path) -> None:
    start_dir = tmp_path / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    start_dir.mkdir(parents=True)
    lnk = start_dir / "Obsidian.lnk"
    lnk.write_bytes(b"")

    uwp_json = json.dumps(
        [{"Name": "Windows Clock", "AppID": "Microsoft.WindowsAlarms_8wekyb3d8bbwe!App"}]
    )

    launcher = AppLauncher()
    with (
        patch.dict("os.environ", {"ProgramData": str(tmp_path), "APPDATA": str(tmp_path / "missing")}),
        patch("jarvis.os_control.app_launcher.sys.platform", "win32"),
        patch(
            "jarvis.os_control.app_launcher.subprocess.run",
            return_value=SimpleNamespace(returncode=0, stdout=uwp_json, stderr=""),
        ),
    ):
        apps = launcher.discover_apps(refresh=True)
        assert "obsidian" in apps
        assert apps["obsidian"].source == "start_menu"
        assert "windows clock" in apps
        assert apps["windows clock"].source == "uwp"

        with patch("jarvis.os_control.app_launcher.subprocess.Popen") as mock_popen:
            res = launcher.launch_app("windows clock")
            assert res["success"] is True
            mock_popen.assert_called_once_with(
                [
                    "explorer.exe",
                    "shell:AppsFolder\\Microsoft.WindowsAlarms_8wekyb3d8bbwe!App",
                ]
            )

        # Unallowlisted UWP AppID must be rejected
        launcher._cache["evil"] = AppEntry(name="Evil", target="Evil.App!Injected", source="uwp")
        bad = launcher.launch_app("evil")
        assert bad["success"] is False
        assert "allowlist" in bad["message"].lower()


# ---------------------------------------------------------------------------
# Window Manager Tests (Mocked user32)
# ---------------------------------------------------------------------------


def test_window_manager_find_and_focus() -> None:
    wm = WindowManager()
    fake_windows = [
        {
            "hwnd": 101,
            "title": "main.py - JARVIS - Visual Studio Code",
            "pid": 4242,
            "process_name": "Code.exe",
            "is_minimized": True,
            "is_maximized": False,
        },
        {
            "hwnd": 202,
            "title": "New Tab - Google Chrome",
            "pid": 5151,
            "process_name": "chrome.exe",
            "is_minimized": False,
            "is_maximized": True,
        },
    ]

    mock_user32 = MagicMock()
    mock_user32.IsIconic.return_value = 1
    mock_user32.GetForegroundWindow.return_value = 202
    mock_user32.GetWindowThreadProcessId.side_effect = [10, 20]
    mock_user32.AttachThreadInput.return_value = 1

    mock_kernel32 = MagicMock()
    mock_kernel32.GetCurrentThreadId.return_value = 30

    with (
        patch.object(wm, "list_windows", return_value=fake_windows),
        patch("jarvis.os_control.window_manager._get_user32", return_value=mock_user32),
        patch("jarvis.os_control.window_manager._get_kernel32", return_value=mock_kernel32),
    ):
        found = wm.find_window("vscode")
        assert found is not None
        assert found["hwnd"] == 101

        res = wm.focus_window("vscode")
        assert res["success"] is True
        mock_user32.ShowWindow.assert_called_with(101, 9)  # SW_RESTORE
        mock_user32.SetForegroundWindow.assert_called_with(101)

        close_res = wm.close_window("chrome")
        assert close_res["success"] is True
        mock_user32.PostMessageW.assert_called_with(202, 0x0010, 0, 0)

        min_all = wm.minimize_all()
        assert min_all["success"] is True


# ---------------------------------------------------------------------------
# System Controls Tests
# ---------------------------------------------------------------------------


def test_system_controls_volume_brightness_battery_screenshot(tmp_path: Path) -> None:
    sc = SystemControls()

    # Brightness unsupported on external monitor -> graceful error
    with (
        patch("jarvis.os_control.system_controls.sys.platform", "win32"),
        patch(
            "jarvis.os_control.system_controls.subprocess.run",
            return_value=SimpleNamespace(returncode=2, stdout="", stderr="Not supported"),
        ),
    ):
        bright_err = sc.set_brightness(60)
        assert bright_err["success"] is False
        assert "unsupported" in bright_err["message"].lower()

    # Battery status via psutil
    with patch("jarvis.os_control.system_controls.psutil") as mock_psutil:
        mock_psutil.sensors_battery.return_value = SimpleNamespace(
            percent=82.5, power_plugged=True, secsleft=3600
        )
        batt = sc.battery_status()
        assert batt["available"] is True
        assert batt["percent"] == 82.5
        assert batt["power_plugged"] is True

    # Volume fallback via keybd_event when pycaw endpoint is None
    mock_user32 = MagicMock()
    with (
        patch("jarvis.os_control.system_controls._endpoint_volume") as mock_ep,
        patch("jarvis.os_control.system_controls._get_user32", return_value=mock_user32),
    ):
        mock_ep.return_value.__enter__.return_value = None
        vol = sc.volume_up()
        assert vol["success"] is True
        assert vol["backend"] == "keybd_event"


# ---------------------------------------------------------------------------
# OSControlService End-to-End Async + EventBus Tests
# ---------------------------------------------------------------------------


def test_os_control_service_route_and_execute_emits_events() -> None:
    async def _run() -> None:
        bus = EventBus()
        sm = StateMachine(event_bus=bus)
        emitted: list[JarvisEvent] = []
        bus.subscribe(EventType.SYSTEM_STATUS, emitted.append)

        mock_launcher = MagicMock(spec=AppLauncher)
        mock_launcher.launch_app.return_value = {
            "success": True,
            "message": "Launched calculator.",
            "app": {"name": "calculator", "target": "calc.exe", "source": "builtin"},
        }

        mock_wm = MagicMock(spec=WindowManager)
        mock_wm.focus_window.return_value = {
            "success": True,
            "message": "Focused 'Visual Studio Code'.",
        }

        mock_sc = MagicMock(spec=SystemControls)
        mock_sc.set_volume.return_value = {
            "success": True,
            "message": "Volume set to 40%.",
            "volume": 40,
        }

        service = OSControlService(
            state_machine=sm,
            event_bus=bus,
            app_launcher=mock_launcher,
            window_manager=mock_wm,
            system_controls=mock_sc,
        )

        r1 = await service.route_and_execute("open calculator app")
        assert isinstance(r1, OSActionResult)
        assert r1.success is True
        assert r1.action == "launch_app"
        mock_launcher.launch_app.assert_called_once_with("calculator")

        r2 = await service.route_and_execute("set volume to 40")
        assert r2.success is True
        assert r2.action == "set_volume"
        mock_sc.set_volume.assert_called_once_with(40)

        r3 = await service.route_and_execute("switch to vscode")
        assert r3.success is True
        assert r3.action == "focus_window"
        mock_wm.focus_window.assert_called_once_with("vscode")

        assert len(emitted) == 3
        assert all(ev.type == EventType.SYSTEM_STATUS for ev in emitted)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# ScreenOperator & Window Action Tests
# ---------------------------------------------------------------------------


def test_screen_operator_executes_gui_actions() -> None:
    async def _run() -> None:
        plan = {
            "actions": [
                {"type": "click", "x": 500, "y": 300},
                {"type": "double_click", "x": 520, "y": 320},
                {"type": "type_text", "text": "25*48"},
                {"type": "press_key", "key": "enter"},
                {"type": "hotkey", "keys": ["ctrl", "c"]},
                {"type": "scroll", "x": 500, "y": 300, "delta": -120},
                {"type": "answer", "text": "Result is 1200."},
            ],
            "summary": "Calculated 25 * 48 = 1200.",
            "done": True,
        }
        mock_swarm = MagicMock()
        mock_swarm.chat = AsyncMock(
            return_value=SimpleNamespace(content=json.dumps(plan))
        )

        mock_user32 = MagicMock()
        op = ScreenOperator(swarm=mock_swarm)

        with (
            patch(
                "jarvis.os_control.screen_operator._capture_screen_sync",
                return_value=("ZmFrZV9qcGVn", 1920, 1080),
            ),
            patch(
                "jarvis.os_control.screen_operator._get_user32",
                return_value=mock_user32,
            ),
        ):
            res = await op.operate("calculate 25 * 48")

        assert res["ok"] is True
        assert res["instruction"] == "calculate 25 * 48"
        assert res["summary"] == "Calculated 25 * 48 = 1200."
        assert len(res["actions_executed"]) == 7
        assert all(a["ok"] is True for a in res["actions_executed"])

        mock_swarm.chat.assert_awaited_once()
        mock_user32.SetCursorPos.assert_any_call(500, 300)
        mock_user32.SetCursorPos.assert_any_call(520, 320)
        assert mock_user32.SendInput.called
        assert mock_user32.keybd_event.called
        mock_user32.mouse_event.assert_any_call(0x0800, 0, 0, -120, 0)

    asyncio.run(_run())


def test_window_manager_snap_and_window_action() -> None:
    wm = WindowManager()
    fake_windows = [
        {
            "hwnd": 777,
            "title": "Calculator",
            "pid": 1234,
            "process_name": "CalculatorApp.exe",
            "is_minimized": False,
            "is_maximized": False,
        }
    ]
    mock_user32 = MagicMock()
    mock_user32.IsIconic.return_value = 0
    mock_user32.GetForegroundWindow.return_value = 777
    mock_user32.GetWindowThreadProcessId.side_effect = [10, 20, 10, 20, 10, 20]
    mock_user32.AttachThreadInput.return_value = 1

    mock_kernel32 = MagicMock()
    mock_kernel32.GetCurrentThreadId.return_value = 30

    with (
        patch.object(wm, "list_windows", return_value=fake_windows),
        patch("jarvis.os_control.window_manager._get_user32", return_value=mock_user32),
        patch("jarvis.os_control.window_manager._get_kernel32", return_value=mock_kernel32),
    ):
        snap_l = wm.window_action("snap_left", target="calculator")
        assert snap_l["success"] is True
        assert snap_l["side"] == "left"

        snap_r = wm.window_action("snap_right", hwnd=777)
        assert snap_r["success"] is True
        assert snap_r["side"] == "right"

        assert wm.window_action("focus", hwnd=777)["success"] is True
        assert wm.window_action("minimize", target="calculator")["success"] is True
        assert wm.window_action("maximize", target="calculator")["success"] is True
        assert wm.window_action("close", target="calculator")["success"] is True
        assert wm.window_action("minimize_all")["success"] is True
        assert wm.window_action("desktop_next")["success"] is True
        assert wm.window_action("desktop_prev")["success"] is True

        bad = wm.window_action("spin_around")
        assert bad["success"] is False


def test_service_operate_screen_and_intent_routing() -> None:
    async def _run() -> None:
        bus = EventBus()
        emitted: list[JarvisEvent] = []
        bus.subscribe(EventType.SYSTEM_STATUS, emitted.append)

        mock_launcher = MagicMock(spec=AppLauncher)
        mock_launcher.launch_app.return_value = {"success": True, "message": "Launched calculator."}

        mock_operator = MagicMock(spec=ScreenOperator)
        mock_operator.operate = AsyncMock(
            return_value={
                "ok": True,
                "instruction": "calculate 25 * 48",
                "actions_executed": [{"type": "type_text", "ok": True}],
                "summary": "Typed 25 * 48.",
            }
        )

        service = OSControlService(
            event_bus=bus,
            app_launcher=mock_launcher,
            screen_operator=mock_operator,
        )

        r1 = await service.route_and_execute("open calculator and calculate 25 * 48")
        assert r1.success is True
        assert r1.action == "operate_screen"
        mock_launcher.launch_app.assert_called_once_with("calculator")
        mock_operator.operate.assert_awaited_once_with("calculate 25 * 48", max_steps=3)

        r2 = await service.route_and_execute("what's on my screen")
        assert r2.success is True
        assert r2.action == "operate_screen"
        assert len(emitted) == 2

    asyncio.run(_run())
