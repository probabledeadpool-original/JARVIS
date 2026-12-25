"""Feature 20 — Flow-State & Focus Guardian for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..events import EventBus, EventType, JarvisEvent
from ..state_machine import StateMachine


class FocusGuardian:
    """Suppresses non-P1 alerts during deep work and flushes them on breaks."""

    def __init__(self, state_machine: StateMachine, event_bus: EventBus) -> None:
        self.state_machine = state_machine
        self.event_bus = event_bus
        self._active: bool = False
        self._reason: str = "idle"
        self._queued_alerts: list[dict[str, Any]] = []

    @property
    def is_active(self) -> bool:
        """Whether deep-work focus mode is currently enabled."""
        return self._active

    async def set_focus_mode(
        self, active: bool, reason: str = "deep_work"
    ) -> dict[str, Any]:
        """Enable or disable deep-work focus mode and notify HUD to dim/restore widgets."""
        self._active = bool(active)
        self._reason = reason
        status = {
            "focus_mode": self._active,
            "dim_hud": self._active,
            "reason": self._reason,
            "state": self.state_machine.state.value,
            "queued_count": len(self._queued_alerts),
        }
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="focus_guardian",
                payload=status,
            )
        )
        return status

    def filter_alert(self, priority: str, alert: dict[str, Any]) -> bool:
        """Return True if alert may surface immediately; False if held in queue."""
        norm_priority = priority.strip().upper()
        if not self._active or norm_priority == "P1":
            return True

        self._queued_alerts.append(
            {
                "priority": norm_priority,
                "alert": dict(alert),
                "queued_at": datetime.now(timezone.utc).isoformat(),
            }
        )
        return False

    async def flush_queued_alerts(self) -> list[dict[str, Any]]:
        """Release all queued non-P1 alerts to the HUD and return them."""
        flushed = list(self._queued_alerts)
        self._queued_alerts.clear()
        if flushed:
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SYSTEM_STATUS,
                    source="focus_guardian",
                    payload={
                        "event": "alerts_flushed",
                        "count": len(flushed),
                        "alerts": flushed,
                    },
                )
            )
        return flushed
