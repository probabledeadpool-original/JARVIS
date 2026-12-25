"""Feature 19 — Cross-Device Phone-to-PC Continuity Hub."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..config import validate_url
from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

_NOISE_APPS = {"systemui", "android.systemui", "com.android.systemui", "battery"}
_NOISE_PATTERN = re.compile(
    r"\b(charging|battery optimization|promo|sale|discount|unsubscribe|tap to dismiss)\b",
    re.IGNORECASE,
)
_URGENT_PATTERN = re.compile(
    r"\b(urgent|asap|emergency|otp|verification code|alert|failed|down|deadline)\b",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class PhoneContinuityHub:
    """Bridges Tasker/MacroDroid webhooks, RTSP phone cameras, and remote commands."""

    def __init__(
        self,
        db: Database,
        event_bus: EventBus,
        swarm: OpenRouterSwarm,
        focus_guardian: Any | None = None,
        camera_watchdog: Any | None = None,
    ) -> None:
        self.db = db
        self.event_bus = event_bus
        self.swarm = swarm
        self.focus_guardian = focus_guardian
        self.camera_watchdog = camera_watchdog
        self._rtsp_cameras: dict[str, dict[str, Any]] = {}

    async def ingest_notification(
        self,
        app_name: str,
        title: str,
        body: str,
        sender: str = "",
    ) -> dict[str, Any]:
        """Filter noise from phone notifications, log important ones, and notify HUD."""
        combined = f"{title} {body}".strip()
        is_noise = (
            not combined
            or app_name.strip().lower() in _NOISE_APPS
            or bool(_NOISE_PATTERN.search(combined))
        )
        if is_noise:
            return {
                "accepted": False,
                "filtered_as_noise": True,
                "priority": "P5",
                "open_loop": None,
            }

        priority = "P1" if _URGENT_PATTERN.search(combined) else "P2"
        loop = await self.db.add_open_loop(
            source=f"phone:{app_name}",
            sender=sender or app_name,
            title=title or app_name,
            summary=body,
            priority=priority,
            raw_payload={
                "app_name": app_name,
                "title": title,
                "body": body,
                "sender": sender,
            },
        )
        if self.focus_guardian is None or self.focus_guardian.filter_alert(
            priority,
            {"open_loop": loop, "app_name": app_name, "source": "phone_continuity"},
        ):
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.OPEN_LOOP_CREATED,
                    source="phone_continuity",
                    payload={"open_loop": loop, "app_name": app_name},
                )
            )
        return {
            "accepted": True,
            "filtered_as_noise": False,
            "priority": priority,
            "open_loop": loop,
        }

    async def register_rtsp_camera(
        self, rtsp_url: str, label: str = "CAM 2"
    ) -> dict[str, Any]:
        """Register a mobile RTSP camera feed for multi-cam monitoring."""
        clean_url = validate_url(rtsp_url, allowed_schemes=("rtsp", "rtsps"))
        camera = {
            "label": label,
            "rtsp_url": clean_url,
            "registered_at": _utc_now(),
        }
        self._rtsp_cameras[label] = camera
        if self.camera_watchdog is not None:
            sources = getattr(self.camera_watchdog.settings, "camera_sources", None)
            if isinstance(sources, list) and clean_url not in sources:
                sources.append(clean_url)
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="phone_continuity",
                payload={"event": "rtsp_camera_registered", **camera},
            )
        )
        return camera

    async def handle_remote_command(
        self, command: str, payload: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute a remote command sent from a paired mobile device."""
        cmd = command.strip().lower()
        data = payload or {}

        if cmd in ("ask", "summarize", "query"):
            prompt = str(data.get("prompt") or data.get("text") or cmd)
            resp = await self.swarm.chat(
                tier="voice_fast",
                messages=[
                    {"role": "system", "content": "You are J.A.R.V.I.S. Answer concisely for mobile."},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=256,
            )
            result: Any = {"reply": resp.content.strip(), "model": resp.model}
        elif cmd == "list_cameras":
            result = {"cameras": list(self._rtsp_cameras.values())}
        else:
            result = {"acknowledged": True, "command": cmd, "payload": data}

        response_envelope = {"ok": True, "command": cmd, "result": result}
        await self.event_bus.connection_manager.broadcast("phone", response_envelope)
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="phone_continuity",
                payload={"event": "remote_command", **response_envelope},
            )
        )
        return response_envelope
