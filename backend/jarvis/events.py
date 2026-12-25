"""Event bus and WebSocket connection manager for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
from collections import defaultdict
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class EventType(str, Enum):
    """Canonical event types emitted across the J.A.R.V.I.S. spine."""

    STATE_CHANGED = "state_changed"
    WAKE_WORD = "wake_word"
    HARD_MUTE = "hard_mute"
    ANOMALY_DETECTED = "anomaly_detected"
    OPEN_LOOP_CREATED = "open_loop_created"
    OPEN_LOOP_UPDATED = "open_loop_updated"
    METRIC_LOGGED = "metric_logged"
    SWARM_JOB_UPDATED = "swarm_job_updated"
    CLIPBOARD_CAPTURED = "clipboard_captured"
    PULSE_TRIGGERED = "pulse_triggered"
    TOOL_FORGED = "tool_forged"
    ROUTINE_EXECUTED = "routine_executed"
    VOICE_TRANSCRIPT = "voice_transcript"
    VOICE_RESPONSE = "voice_response"
    SYSTEM_STATUS = "system_status"
    ERROR = "error"


class JarvisEvent(BaseModel):
    """Structured event envelope for internal pub/sub and HUD WebSocket streaming."""

    type: EventType | str
    payload: dict[str, Any] = Field(default_factory=dict)
    source: str = "system"
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def event_name(self) -> str:
        """Return normalized string event type."""
        return self.type.value if isinstance(self.type, EventType) else str(self.type)


class ConnectionManager:
    """Manages WebSocket connections across hud, extension, and phone channels."""

    DEFAULT_CHANNELS: tuple[str, ...] = ("hud", "extension", "phone")

    def __init__(self) -> None:
        self._channels: dict[str, set[Any]] = {
            ch: set() for ch in self.DEFAULT_CHANNELS
        }
        self._lock = asyncio.Lock()

    async def connect(self, channel: str, websocket: Any) -> None:
        """Accept (if supported) and register a WebSocket client on a channel."""
        accept_fn = getattr(websocket, "accept", None)
        if callable(accept_fn):
            res = accept_fn()
            if inspect.isawaitable(res):
                await res
        async with self._lock:
            self._channels.setdefault(channel, set()).add(websocket)

    def disconnect(self, channel: str, websocket: Any) -> None:
        """Remove a WebSocket client from a channel."""
        clients = self._channels.get(channel)
        if clients is not None:
            clients.discard(websocket)

    def connection_count(self, channel: str | None = None) -> int:
        """Return active WebSocket count for a specific channel or across all channels."""
        if channel is not None:
            return len(self._channels.get(channel, ()))
        return sum(len(clients) for clients in self._channels.values())

    async def broadcast(
        self, channel: str, data: dict[str, Any] | str | BaseModel
    ) -> None:
        """Broadcast JSON-serializable data to all clients in a channel."""
        async with self._lock:
            clients = list(self._channels.get(channel, ()))
        if not clients:
            return

        if isinstance(data, BaseModel):
            payload_text = data.model_dump_json()
        elif isinstance(data, str):
            payload_text = data
        else:
            payload_text = json.dumps(data, default=str)

        dead: list[Any] = []
        for ws in clients:
            try:
                send_text = getattr(ws, "send_text", None)
                if callable(send_text):
                    res = send_text(payload_text)
                    if inspect.isawaitable(res):
                        await res
                else:
                    send_json = getattr(ws, "send_json", None)
                    if callable(send_json):
                        obj = (
                            data.model_dump(mode="json")
                            if isinstance(data, BaseModel)
                            else data
                        )
                        res = send_json(obj)
                        if inspect.isawaitable(res):
                            await res
            except Exception as exc:  # pragma: no cover - defensive dead-socket cleanup
                logger.debug("Removing dead WebSocket on channel %s: %s", channel, exc)
                dead.append(ws)

        if dead:
            async with self._lock:
                ch_set = self._channels.get(channel)
                if ch_set is not None:
                    for ws in dead:
                        ch_set.discard(ws)

    async def close_all(self, code: int = 1000, reason: str = "Hard Mute") -> None:
        """Close all WebSocket connections across all channels (used by Hard Mute)."""
        async with self._lock:
            snapshot = [
                (channel, list(clients)) for channel, clients in self._channels.items()
            ]
            for clients in self._channels.values():
                clients.clear()

        for channel, clients in snapshot:
            for ws in clients:
                close_fn = getattr(ws, "close", None)
                if not callable(close_fn):
                    continue
                try:
                    res = close_fn(code=code, reason=reason)
                    if inspect.isawaitable(res):
                        await res
                except TypeError:
                    try:
                        res = close_fn()
                        if inspect.isawaitable(res):
                            await res
                    except Exception as exc:  # pragma: no cover
                        logger.debug("Error closing WS on %s: %s", channel, exc)
                except Exception as exc:  # pragma: no cover
                    logger.debug("Error closing WS on %s: %s", channel, exc)


EventCallback = Callable[[JarvisEvent], Any]


class EventBus:
    """Async event bus that fans out to in-process subscribers and /ws/hud."""

    def __init__(self, connection_manager: ConnectionManager | None = None) -> None:
        self.connection_manager = connection_manager or ConnectionManager()
        self._subscribers: dict[str, list[EventCallback]] = defaultdict(list)

    @staticmethod
    def _normalize_key(event_type_or_star: EventType | str) -> str:
        if isinstance(event_type_or_star, EventType):
            return event_type_or_star.value
        return str(event_type_or_star)

    def subscribe(
        self, event_type_or_star: EventType | str, callback: EventCallback
    ) -> Callable[[], None]:
        """Subscribe a sync or async callback to an event type or '*' wildcard."""
        key = self._normalize_key(event_type_or_star)
        self._subscribers[key].append(callback)

        def _unsubscribe() -> None:
            self.unsubscribe(key, callback)

        return _unsubscribe

    def unsubscribe(
        self, event_type_or_star: EventType | str, callback: EventCallback
    ) -> None:
        """Remove a previously registered callback."""
        key = self._normalize_key(event_type_or_star)
        callbacks = self._subscribers.get(key)
        if not callbacks:
            return
        try:
            callbacks.remove(callback)
        except ValueError:
            pass

    async def publish(self, event: JarvisEvent) -> None:
        """Publish an event to matching subscribers and broadcast to /ws/hud."""
        key = event.event_name()
        callbacks = list(self._subscribers.get(key, ())) + list(
            self._subscribers.get("*", ())
        )
        for cb in callbacks:
            try:
                res = cb(event)
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                logger.exception("Event subscriber failed for %s: %s", key, exc)

        await self.connection_manager.broadcast("hud", event.model_dump(mode="json"))
