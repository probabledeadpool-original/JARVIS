"""Global runtime state machine and Hard Mute controller for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import inspect
import logging
import threading
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Callable

from .events import EventBus, EventType, JarvisEvent

logger = logging.getLogger(__name__)

HookCallback = Callable[[], Any]


class JarvisState(str, Enum):
    """Operational states of the J.A.R.V.I.S. runtime."""

    IDLE = "IDLE"
    ACTIVE = "ACTIVE"
    WATCHDOG = "WATCHDOG"
    MUTED = "MUTED"


class StateMachine:
    """Manages state transitions, Hard Mute hooks, wake hooks, and Ctrl+Shift+M hotkey."""

    def __init__(
        self,
        event_bus: EventBus | None = None,
        initial_state: JarvisState = JarvisState.IDLE,
        enable_hotkey: bool = False,
    ) -> None:
        self._state: JarvisState = initial_state
        self._last_reason: str = "init"
        self._updated_at: datetime = datetime.now(timezone.utc)
        self._event_bus = event_bus
        self._lock = asyncio.Lock()
        self._mute_hooks: list[HookCallback] = []
        self._wake_hooks: list[HookCallback] = []
        self._hotkey_listener: Any = None
        self._hotkey_thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None

        if enable_hotkey:
            self.start_hotkey_listener()

    @property
    def state(self) -> JarvisState:
        """Current operational state."""
        return self._state

    @property
    def is_muted(self) -> bool:
        """Whether J.A.R.V.I.S. is currently in Hard Mute."""
        return self._state == JarvisState.MUTED

    @property
    def last_reason(self) -> str:
        """Reason string for the most recent state transition."""
        return self._last_reason

    @property
    def updated_at(self) -> datetime:
        """UTC timestamp of the most recent state transition."""
        return self._updated_at

    def register_mute_hook(self, cb: HookCallback) -> None:
        """Register a sync or async callback invoked during hard_mute()."""
        self._mute_hooks.append(cb)

    def register_wake_hook(self, cb: HookCallback) -> None:
        """Register a sync or async callback invoked during wake()."""
        self._wake_hooks.append(cb)

    async def _run_hooks(self, hooks: list[HookCallback], label: str) -> None:
        for cb in list(hooks):
            try:
                res = cb()
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                logger.exception("Error executing %s hook: %s", label, exc)

    async def transition(
        self, new_state: JarvisState, reason: str = ""
    ) -> JarvisState:
        """Transition to new_state and emit STATE_CHANGED on the EventBus."""
        async with self._lock:
            previous = self._state
            self._state = new_state
            self._last_reason = reason or f"{previous.value}->{new_state.value}"
            self._updated_at = datetime.now(timezone.utc)

        if self._event_bus is not None:
            await self._event_bus.publish(
                JarvisEvent(
                    type=EventType.STATE_CHANGED,
                    source="state_machine",
                    payload={
                        "previous": previous.value,
                        "state": new_state.value,
                        "reason": self._last_reason,
                    },
                )
            )
        return self._state

    async def hard_mute(self, reason: str = "hard_mute") -> JarvisState:
        """Immediately mute all sensors/actuators, close WebSockets, and enter MUTED."""
        await self.transition(JarvisState.MUTED, reason=reason)
        await self._run_hooks(self._mute_hooks, "mute")
        if self._event_bus is not None:
            await self._event_bus.publish(
                JarvisEvent(
                    type=EventType.HARD_MUTE,
                    source="state_machine",
                    payload={"reason": reason, "state": JarvisState.MUTED.value},
                )
            )
            await self._event_bus.connection_manager.close_all(
                code=1000, reason=f"Hard Mute: {reason}"
            )
        return self._state

    async def wake(self, reason: str = "wake_word") -> JarvisState:
        """Exit IDLE/MUTED into ACTIVE and invoke registered wake hooks."""
        await self.transition(JarvisState.ACTIVE, reason=reason)
        await self._run_hooks(self._wake_hooks, "wake")
        if self._event_bus is not None:
            await self._event_bus.publish(
                JarvisEvent(
                    type=EventType.WAKE_WORD,
                    source="state_machine",
                    payload={"reason": reason, "state": JarvisState.ACTIVE.value},
                )
            )
        return self._state

    def start_hotkey_listener(
        self, loop: asyncio.AbstractEventLoop | None = None
    ) -> bool:
        """Start optional global Ctrl+Shift+M Hard Mute hotkey listener via pynput."""
        if self._hotkey_listener is not None:
            return True
        try:
            from pynput import keyboard  # type: ignore[import-not-found]
        except ImportError:
            logger.info("pynput not installed; global Ctrl+Shift+M hotkey disabled.")
            return False

        if loop is not None:
            self._loop = loop
        else:
            try:
                self._loop = asyncio.get_running_loop()
            except RuntimeError:
                self._loop = None

        def _on_hotkey() -> None:
            target_loop = self._loop
            if target_loop is not None and target_loop.is_running():
                asyncio.run_coroutine_threadsafe(
                    self.hard_mute(reason="hotkey_ctrl_shift_m"), target_loop
                )
            else:
                asyncio.run(self.hard_mute(reason="hotkey_ctrl_shift_m"))

        try:
            listener = keyboard.GlobalHotKeys({"<ctrl>+<shift>+m": _on_hotkey})
            self._hotkey_listener = listener
            thread = threading.Thread(
                target=listener.run,
                name="jarvis-hotkey-listener",
                daemon=True,
            )
            self._hotkey_thread = thread
            thread.start()
            return True
        except Exception as exc:  # pragma: no cover - headless/CI display server absent
            logger.warning("Failed to start Ctrl+Shift+M hotkey listener: %s", exc)
            self._hotkey_listener = None
            return False

    def stop_hotkey_listener(self) -> None:
        """Stop the global hotkey listener if running."""
        listener = self._hotkey_listener
        self._hotkey_listener = None
        if listener is not None:
            try:
                listener.stop()
            except Exception as exc:  # pragma: no cover
                logger.debug("Error stopping hotkey listener: %s", exc)
