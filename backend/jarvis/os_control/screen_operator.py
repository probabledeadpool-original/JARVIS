"""Screen-Vision OS Operator: captures screen, plans GUI actions via vision LLM, executes via user32."""

from __future__ import annotations

import asyncio
import base64
import ctypes
import ctypes.wintypes
import io
import json
import logging
import sys
import time
from typing import Any

from ..llm_swarm import OpenRouterSwarm
from .system_controls import SystemControls
from .window_manager import WindowManager

logger = logging.getLogger(__name__)

# Win32 mouse & keyboard constants
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004

_VK_MAP: dict[str, int] = {
    "enter": 0x0D,
    "return": 0x0D,
    "tab": 0x09,
    "escape": 0x1B,
    "esc": 0x1B,
    "backspace": 0x08,
    "space": 0x20,
    "up": 0x26,
    "down": 0x28,
    "left": 0x25,
    "right": 0x27,
    "delete": 0x2E,
    "del": 0x2E,
    "home": 0x24,
    "end": 0x23,
    "pageup": 0x21,
    "pagedown": 0x22,
    "ctrl": 0x11,
    "control": 0x11,
    "alt": 0x12,
    "menu": 0x12,
    "shift": 0x10,
    "win": 0x5B,
    "lwin": 0x5B,
    "f1": 0x70,
    "f2": 0x71,
    "f3": 0x72,
    "f4": 0x73,
    "f5": 0x74,
    "f6": 0x75,
    "f7": 0x76,
    "f8": 0x77,
    "f9": 0x78,
    "f10": 0x79,
    "f11": 0x7A,
    "f12": 0x7B,
}

_VISION_SYSTEM_PROMPT = (
    "You are a Windows 11 GUI automation agent. Given a screenshot (width x height) and a user "
    "instruction, return ONLY valid JSON with keys:\n"
    '{"actions": [{"type": "click"|"double_click"|"type_text"|"press_key"|"hotkey"|"scroll"|"answer", '
    '"x": int, "y": int, "text": str, "key": str, "keys": [str], "delta": int}], '
    '"summary": str, "done": bool}.\n'
    "Use pixel coordinates matching the screenshot dimensions. Keep actions minimal and accurate."
)


def _get_user32() -> Any | None:
    if sys.platform != "win32":
        return None
    windll = getattr(ctypes, "windll", None)
    return getattr(windll, "user32", None) if windll is not None else None


# Win32 SendInput structures (full union ensures exact 64-bit struct size = 40 bytes)
class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.wintypes.LONG),
        ("dy", ctypes.wintypes.LONG),
        ("mouseData", ctypes.wintypes.DWORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.wintypes.WORD),
        ("wScan", ctypes.wintypes.WORD),
        ("dwFlags", ctypes.wintypes.DWORD),
        ("time", ctypes.wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.wintypes.DWORD),
        ("wParamL", ctypes.wintypes.WORD),
        ("wParamH", ctypes.wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


def _resolve_vk(key: str) -> int | None:
    k = key.strip().lower()
    if k in _VK_MAP:
        return _VK_MAP[k]
    if len(k) == 1 and k.isalnum():
        return ord(k.upper())
    return None


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _capture_screen_sync() -> tuple[str, int, int]:
    """Capture primary monitor as base64 JPEG + (width, height)."""
    try:
        import mss  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]

        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            shot = sct.grab(monitor)
            img = Image.frombytes("RGB", (shot.width, shot.height), shot.bgra, "raw", "BGRX")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=80)
            return base64.b64encode(buf.getvalue()).decode("ascii"), shot.width, shot.height
    except ImportError:
        pass
    except Exception as exc:
        logger.debug("mss screen capture failed: %s", exc)

    try:
        from PIL import ImageGrab  # type: ignore[import-not-found]

        img = ImageGrab.grab()
        width, height = img.size
        buf = io.BytesIO()
        img.convert("RGB").save(buf, format="JPEG", quality=80)
        return base64.b64encode(buf.getvalue()).decode("ascii"), width, height
    except Exception as exc:
        logger.debug("PIL.ImageGrab capture failed: %s", exc)
        return "", 0, 0


class ScreenOperator:
    """Vision-guided GUI automation operator for Windows 11."""

    def __init__(
        self,
        swarm: OpenRouterSwarm | None = None,
        window_manager: WindowManager | None = None,
        system_controls: SystemControls | None = None,
    ) -> None:
        self.swarm = swarm
        self.window_manager = window_manager or WindowManager()
        self.system_controls = system_controls or SystemControls()

    def _send_unicode_text(self, user32: Any, text: str) -> None:
        if not text:
            return
        inputs: list[_INPUT] = []
        for ch in text:
            code = ord(ch)
            down = _INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUT_UNION(
                    ki=_KEYBDINPUT(wVk=0, wScan=code, dwFlags=KEYEVENTF_UNICODE, time=0, dwExtraInfo=0)
                ),
            )
            up = _INPUT(
                type=INPUT_KEYBOARD,
                union=_INPUT_UNION(
                    ki=_KEYBDINPUT(
                        wVk=0,
                        wScan=code,
                        dwFlags=KEYEVENTF_UNICODE | KEYEVENTF_KEYUP,
                        time=0,
                        dwExtraInfo=0,
                    )
                ),
            )
            inputs.extend((down, up))
        arr = (_INPUT * len(inputs))(*inputs)
        user32.SendInput(len(inputs), ctypes.byref(arr), ctypes.sizeof(_INPUT))

    def _execute_action_sync(self, action: dict[str, Any]) -> dict[str, Any]:
        """Execute a single GUI action via ctypes.windll.user32."""
        atype = str(action.get("type") or "").strip().lower()
        if atype == "answer":
            return {"type": "answer", "ok": True, "text": str(action.get("text") or "")}

        user32 = _get_user32()
        if user32 is None:
            return {"type": atype, "ok": False, "error": "Windows user32 unavailable."}

        if atype in ("click", "double_click"):
            x = int(action.get("x", 0))
            y = int(action.get("y", 0))
            user32.SetCursorPos(x, y)
            clicks = 2 if atype == "double_click" else 1
            for idx in range(clicks):
                user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                if idx == 0 and clicks == 2:
                    time.sleep(0.03)
            return {"type": atype, "ok": True, "x": x, "y": y}

        if atype == "type_text":
            text = str(action.get("text") or "")
            self._send_unicode_text(user32, text)
            return {"type": atype, "ok": True, "length": len(text)}

        if atype == "press_key":
            key_name = str(action.get("key") or "")
            vk = _resolve_vk(key_name)
            if vk is None:
                return {"type": atype, "ok": False, "error": f"Unknown key '{key_name}'."}
            user32.keybd_event(vk, 0, 0, 0)
            user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            return {"type": atype, "ok": True, "key": key_name}

        if atype == "hotkey":
            raw_keys = action.get("keys") or []
            vks = [vk for k in raw_keys if (vk := _resolve_vk(str(k))) is not None]
            if not vks or len(vks) != len(raw_keys):
                return {"type": atype, "ok": False, "error": f"Invalid hotkey {raw_keys!r}."}
            for vk in vks:
                user32.keybd_event(vk, 0, 0, 0)
            for vk in reversed(vks):
                user32.keybd_event(vk, 0, KEYEVENTF_KEYUP, 0)
            return {"type": atype, "ok": True, "keys": list(raw_keys)}

        if atype == "scroll":
            delta = int(action.get("delta", 0))
            if "x" in action and "y" in action:
                user32.SetCursorPos(int(action["x"]), int(action["y"]))
            user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta, 0)
            return {"type": atype, "ok": True, "delta": delta}

        return {"type": atype, "ok": False, "error": f"Unsupported action type '{atype}'."}

    async def operate(self, instruction: str, max_steps: int = 3) -> dict[str, Any]:
        """Capture screen, plan GUI actions with vision swarm, and execute them."""
        if self.swarm is None:
            return {
                "ok": False,
                "instruction": instruction,
                "actions_executed": [],
                "summary": "Vision swarm unavailable.",
            }

        executed: list[dict[str, Any]] = []
        last_summary = ""
        steps = max(1, int(max_steps))

        for step in range(steps):
            img_b64, width, height = await asyncio.to_thread(_capture_screen_sync)
            if not img_b64:
                return {
                    "ok": False,
                    "instruction": instruction,
                    "actions_executed": executed,
                    "summary": "Screen capture unavailable.",
                }

            prompt = (
                f"Screen size: {width}x{height}. Step {step + 1}/{steps}.\n"
                f"Instruction: {instruction}"
            )
            if executed:
                prompt += f"\nPreviously executed: {json.dumps(executed[-5:])}"

            resp = await self.swarm.chat(
                tier="vision",
                messages=[
                    {"role": "system", "content": _VISION_SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                images=[img_b64],
                temperature=0.1,
                max_tokens=512,
                json_mode=True,
            )

            try:
                plan = json.loads(_strip_json_fences(resp.content))
            except Exception as exc:
                logger.debug("ScreenOperator JSON parse failed: %s", exc)
                last_summary = resp.content.strip() or "Failed to parse vision plan."
                break

            if not isinstance(plan, dict):
                break

            last_summary = str(plan.get("summary") or "")
            actions = plan.get("actions") or []
            if not isinstance(actions, list) or not actions:
                break

            has_answer = False
            for act in actions:
                if not isinstance(act, dict):
                    continue
                res = await asyncio.to_thread(self._execute_action_sync, act)
                executed.append(res)
                if res.get("type") == "answer":
                    has_answer = True
                    if not last_summary and res.get("text"):
                        last_summary = str(res["text"])

            done = plan.get("done")
            if done is True or done is None or has_answer:
                break
            await asyncio.sleep(0.25)

        return {
            "ok": True,
            "instruction": instruction,
            "actions_executed": executed,
            "summary": last_summary or f"Completed '{instruction}'.",
        }
