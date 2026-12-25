"""Two-stage natural language intent router for Windows 11 OS control."""

from __future__ import annotations

import json
import logging
import re
from typing import Any, Callable

from pydantic import BaseModel, Field

from ..llm_swarm import OpenRouterSwarm
from .app_launcher import normalize_app_query

logger = logging.getLogger(__name__)


class OSIntent(BaseModel):
    """Structured OS control intent parsed from natural language."""

    action: str
    target: str | None = None
    value: int | str | bool | None = None
    confidence: float = 1.0
    source: str = "regex"


class OSActionResult(BaseModel):
    """Standardized result returned by OSControlService actions."""

    success: bool
    action: str
    message: str
    data: dict[str, Any] = Field(default_factory=dict)
    intent: OSIntent | None = None


_SYSTEM_PROMPT = (
    "You are an OS control intent parser for Windows 11. "
    "Return ONLY valid JSON with keys: "
    '{"action": str, "target": str|null, "value": int|str|bool|null, "confidence": float}. '
    "Allowed actions: launch_app, focus_window, minimize_window, maximize_window, "
    "close_window, minimize_all, virtual_desktop_next, virtual_desktop_prev, "
    "set_volume, volume_up, volume_down, mute_audio, media_play_pause, "
    "media_next, media_prev, set_brightness, lock_screen, battery_status, "
    "take_screenshot, list_windows, list_apps, operate_screen, unknown."
)

_ALLOWED_ACTIONS = {
    "launch_app",
    "focus_window",
    "minimize_window",
    "maximize_window",
    "close_window",
    "minimize_all",
    "virtual_desktop_next",
    "virtual_desktop_prev",
    "set_volume",
    "volume_up",
    "volume_down",
    "mute_audio",
    "media_play_pause",
    "media_next",
    "media_prev",
    "set_brightness",
    "lock_screen",
    "battery_status",
    "take_screenshot",
    "list_windows",
    "list_apps",
    "operate_screen",
    "unknown",
}

PatternHandler = Callable[[re.Match[str]], OSIntent]


def _compile_rules() -> list[tuple[re.Pattern[str], PatternHandler]]:
    return [
        # System & desktop shortcuts (check before generic minimize/close)
        (
            re.compile(r"^(?:minimize all(?: windows)?|show desktop|hide all windows)$", re.I),
            lambda _m: OSIntent(action="minimize_all"),
        ),
        (
            re.compile(r"^(?:lock(?: the)? (?:screen|pc|computer|workstation))$", re.I),
            lambda _m: OSIntent(action="lock_screen"),
        ),
        (
            re.compile(r"^(?:take(?: a)? )?(?:screenshot|screen ?shot|capture screen)$", re.I),
            lambda _m: OSIntent(action="take_screenshot"),
        ),
        (
            re.compile(r"^(?:check |get |show )?battery(?: status| level)?$", re.I),
            lambda _m: OSIntent(action="battery_status"),
        ),
        (
            re.compile(r"^(?:list|show)(?: open)? windows$", re.I),
            lambda _m: OSIntent(action="list_windows"),
        ),
        (
            re.compile(r"^(?:list|show)(?: installed| available)? apps$", re.I),
            lambda _m: OSIntent(action="list_apps"),
        ),
        (
            re.compile(r"^(?:next|switch to next|move to next)(?: virtual)? desktop$", re.I),
            lambda _m: OSIntent(action="virtual_desktop_next"),
        ),
        (
            re.compile(
                r"^(?:prev|previous|switch to prev(?:ious)?|move to prev(?:ious)?)(?: virtual)? desktop$",
                re.I,
            ),
            lambda _m: OSIntent(action="virtual_desktop_prev"),
        ),
        # Audio & volume
        (
            re.compile(
                r"^(?:set |change )?(?:the )?volume(?: level)?(?: to)?\s+(\d{1,3})\s*%?$",
                re.I,
            ),
            lambda m: OSIntent(
                action="set_volume", value=max(0, min(100, int(m.group(1))))
            ),
        ),
        (
            re.compile(r"^(?:turn |volume )?(?:up|increase|raise)(?: the)?(?: volume)?$", re.I),
            lambda _m: OSIntent(action="volume_up"),
        ),
        (
            re.compile(r"^volume up$", re.I),
            lambda _m: OSIntent(action="volume_up"),
        ),
        (
            re.compile(r"^(?:turn |volume )?(?:down|decrease|lower)(?: the)?(?: volume)?$", re.I),
            lambda _m: OSIntent(action="volume_down"),
        ),
        (
            re.compile(r"^volume down$", re.I),
            lambda _m: OSIntent(action="volume_down"),
        ),
        (
            re.compile(r"^unmute(?: audio| volume| sound)?$", re.I),
            lambda _m: OSIntent(action="mute_audio", value=False),
        ),
        (
            re.compile(r"^mute(?: audio| volume| sound)?$", re.I),
            lambda _m: OSIntent(action="mute_audio", value=True),
        ),
        # Media controls
        (
            re.compile(
                r"^(?:media )?(?:play\s*/?\s*pause|pause|resume)(?: media| music| playback)?$",
                re.I,
            ),
            lambda _m: OSIntent(action="media_play_pause"),
        ),
        (
            re.compile(r"^(?:media )?(?:next|skip)(?: track| song)?$", re.I),
            lambda _m: OSIntent(action="media_next"),
        ),
        (
            re.compile(r"^(?:media )?(?:prev|previous)(?: track| song)?$", re.I),
            lambda _m: OSIntent(action="media_prev"),
        ),
        # Brightness
        (
            re.compile(
                r"^(?:set |change )?(?:the )?(?:screen )?brightness(?: to)?\s+(\d{1,3})\s*%?$",
                re.I,
            ),
            lambda m: OSIntent(
                action="set_brightness", value=max(0, min(100, int(m.group(1))))
            ),
        ),
        # Window management
        (
            re.compile(r"^(?:switch to|focus|bring up|go to)\s+(.+)$", re.I),
            lambda m: OSIntent(
                action="focus_window", target=normalize_app_query(m.group(1))
            ),
        ),
        (
            re.compile(r"^minimize(?:\s+(.+))?$", re.I),
            lambda m: OSIntent(
                action="minimize_window",
                target=normalize_app_query(m.group(1)) if m.group(1) else None,
            ),
        ),
        (
            re.compile(r"^maximize(?:\s+(.+))?$", re.I),
            lambda m: OSIntent(
                action="maximize_window",
                target=normalize_app_query(m.group(1)) if m.group(1) else None,
            ),
        ),
        (
            re.compile(r"^close(?:\s+(.+))?$", re.I),
            lambda m: OSIntent(
                action="close_window",
                target=normalize_app_query(m.group(1)) if m.group(1) else None,
            ),
        ),
        # Screen-Vision OS Operator (multi-step app+action, screen reading, GUI actions)
        (
            re.compile(r"^(?:open|launch|start|run)\s+(.+?)\s+(?:and|then)\s+(.+)$", re.I),
            lambda m: OSIntent(
                action="operate_screen",
                target=normalize_app_query(m.group(1)),
                value=m.group(2).strip(),
            ),
        ),
        (
            re.compile(
                r"^(?:what(?:'s| is) on (?:my |the )?screen|read (?:my |the )?screen|describe (?:my |the )?screen)(?:.*)$",
                re.I,
            ),
            lambda m: OSIntent(action="operate_screen", value=m.group(0).strip()),
        ),
        (
            re.compile(r"^(?:click|double[- ]?click|type|press|scroll)\s+(.+)$", re.I),
            lambda m: OSIntent(action="operate_screen", value=m.group(0).strip()),
        ),
        # App launching
        (
            re.compile(r"^(?:open|launch|start|run)\s+(.+)$", re.I),
            lambda m: OSIntent(
                action="launch_app", target=normalize_app_query(m.group(1))
            ),
        ),
    ]


_REGEX_RULES = _compile_rules()


class OSIntentRouter:
    """Two-stage intent router: deterministic regex fast-path + LLM triage fallback."""

    def __init__(self, swarm: OpenRouterSwarm | None = None) -> None:
        self.swarm = swarm

    def route_regex(self, text: str) -> OSIntent | None:
        """Stage 1: Sub-millisecond deterministic regex matching."""
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return None
        for pattern, handler in _REGEX_RULES:
            match = pattern.match(cleaned)
            if match is not None:
                return handler(match)
        return None

    async def route(self, text: str) -> OSIntent:
        """Route natural language text via Stage 1 regex, falling back to Stage 2 LLM."""
        fast = self.route_regex(text)
        if fast is not None:
            return fast

        if self.swarm is None:
            return OSIntent(action="unknown", target=text.strip(), confidence=0.0, source="none")

        try:
            resp = await self.swarm.chat(
                tier="triage",
                messages=[
                    {"role": "system", "content": _SYSTEM_PROMPT},
                    {"role": "user", "content": text},
                ],
                temperature=0.0,
                max_tokens=150,
                json_mode=True,
            )
            data = json.loads(resp.content)
            if isinstance(data, dict):
                action = str(data.get("action") or "unknown")
                if action not in _ALLOWED_ACTIONS:
                    action = "unknown"
                return OSIntent(
                    action=action,
                    target=data.get("target"),
                    value=data.get("value"),
                    confidence=float(data.get("confidence", 0.5 if action != "unknown" else 0.0)),
                    source="llm",
                )
        except Exception as exc:
            logger.debug("LLM intent fallback failed: %s", exc)

        return OSIntent(action="unknown", target=text.strip(), confidence=0.0, source="llm")
