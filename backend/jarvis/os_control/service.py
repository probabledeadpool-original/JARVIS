"""Async OSControlService orchestrating Windows 11 navigation and control."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable

from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm
from ..state_machine import StateMachine
from .app_launcher import AppLauncher
from .intent_router import OSActionResult, OSIntent, OSIntentRouter
from .screen_operator import ScreenOperator
from .system_controls import SystemControls
from .window_manager import WindowManager

logger = logging.getLogger(__name__)


class OSControlService:
    """Async facade for Windows 11 app launching, window management, and system controls."""

    def __init__(
        self,
        state_machine: StateMachine | None = None,
        event_bus: EventBus | None = None,
        swarm: OpenRouterSwarm | None = None,
        app_launcher: AppLauncher | None = None,
        window_manager: WindowManager | None = None,
        system_controls: SystemControls | None = None,
        router: OSIntentRouter | None = None,
        screen_operator: ScreenOperator | None = None,
    ) -> None:
        self.state_machine = state_machine
        self.event_bus = event_bus
        self.swarm = swarm
        self.app_launcher = app_launcher or AppLauncher()
        self.window_manager = window_manager or WindowManager()
        self.system_controls = system_controls or SystemControls()
        self.router = router or OSIntentRouter(swarm=swarm)
        self.screen_operator = screen_operator or ScreenOperator(
            swarm=swarm,
            window_manager=self.window_manager,
            system_controls=self.system_controls,
        )

    async def _emit_status(self, result: OSActionResult) -> None:
        if self.event_bus is None:
            return
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="os_control",
                payload={
                    "action": result.action,
                    "success": result.success,
                    "message": result.message,
                    "data": result.data,
                },
            )
        )

    def _build_dispatch_table(self, intent: OSIntent) -> dict[str, Callable[[], dict[str, Any]]]:
        target = intent.target or ""
        val = intent.value
        return {
            "launch_app": lambda: self.app_launcher.launch_app(target),
            "focus_window": lambda: self.window_manager.focus_window(target),
            "minimize_window": lambda: self.window_manager.minimize_window(intent.target),
            "maximize_window": lambda: self.window_manager.maximize_window(intent.target),
            "close_window": lambda: self.window_manager.close_window(intent.target),
            "minimize_all": self.window_manager.minimize_all,
            "virtual_desktop_next": self.window_manager.virtual_desktop_next,
            "virtual_desktop_prev": self.window_manager.virtual_desktop_prev,
            "set_volume": lambda: self.system_controls.set_volume(
                int(val) if val is not None else 50
            ),
            "volume_up": self.system_controls.volume_up,
            "volume_down": self.system_controls.volume_down,
            "mute_audio": lambda: self.system_controls.mute_audio(
                bool(val) if isinstance(val, bool) else None
            ),
            "media_play_pause": self.system_controls.media_play_pause,
            "media_next": self.system_controls.media_next,
            "media_prev": self.system_controls.media_prev,
            "set_brightness": lambda: self.system_controls.set_brightness(
                int(val) if val is not None else 50
            ),
            "lock_screen": self.system_controls.lock_screen,
            "battery_status": self.system_controls.battery_status,
            "take_screenshot": lambda: self.system_controls.take_screenshot(
                str(val) if isinstance(val, str) and val else None
            ),
            "list_windows": lambda: {
                "success": True,
                "message": "Listed open windows.",
                "windows": self.window_manager.list_windows(),
            },
            "list_apps": lambda: {
                "success": True,
                "message": "Listed discovered applications.",
                "apps": self.app_launcher.list_apps(),
            },
        }

    async def execute_intent(self, intent: OSIntent) -> OSActionResult:
        """Execute a structured OSIntent off the event loop and emit SYSTEM_STATUS."""
        if intent.action == "operate_screen":
            launch_res: dict[str, Any] | None = None
            if intent.target:
                launch_res = await asyncio.to_thread(self.app_launcher.launch_app, intent.target)
                await asyncio.sleep(0.5)
            instruction = str(intent.value or intent.target or "").strip()
            op_res = await self.operate_screen(instruction)
            if launch_res is not None:
                op_res = {**op_res, "launched": launch_res}
            result = OSActionResult(
                success=bool(op_res.get("ok", False)),
                action="operate_screen",
                message=str(op_res.get("summary") or f"Executed '{instruction}'."),
                data=op_res,
                intent=intent,
            )
            return result

        dispatch = self._build_dispatch_table(intent)
        handler = dispatch.get(intent.action)
        if handler is None:
            result = OSActionResult(
                success=False,
                action=intent.action,
                message=f"Unsupported or unknown OS action: '{intent.action}'.",
                intent=intent,
            )
            await self._emit_status(result)
            return result

        raw = await asyncio.to_thread(handler)
        success = bool(raw.get("success", raw.get("available", False)))
        message = str(raw.get("message") or f"Executed {intent.action}.")
        result = OSActionResult(
            success=success,
            action=intent.action,
            message=message,
            data=raw,
            intent=intent,
        )
        await self._emit_status(result)
        return result

    async def route_and_execute(self, text: str) -> OSActionResult:
        """Parse natural language text into an OSIntent and execute it."""
        intent = await self.router.route(text)
        return await self.execute_intent(intent)

    async def launch_app(self, name: str) -> OSActionResult:
        """Launch an application by name or alias."""
        return await self.execute_intent(
            OSIntent(action="launch_app", target=name, source="direct")
        )

    async def list_apps(self, refresh: bool = False) -> list[dict[str, Any]]:
        """Return discovered Windows 11 applications."""
        return await asyncio.to_thread(self.app_launcher.list_apps, refresh)

    async def list_windows(self) -> list[dict[str, Any]]:
        """Return visible top-level windows."""
        return await asyncio.to_thread(self.window_manager.list_windows)

    async def operate_screen(self, instruction: str, max_steps: int = 3) -> dict[str, Any]:
        """Run the vision-guided ScreenOperator for a natural language GUI instruction."""
        res = await self.screen_operator.operate(instruction, max_steps=max_steps)
        if self.event_bus is not None:
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SYSTEM_STATUS,
                    source="os_control",
                    payload={
                        "action": "operate_screen",
                        "success": bool(res.get("ok", False)),
                        "message": str(res.get("summary") or ""),
                        "data": res,
                    },
                )
            )
        return res

    async def window_action(
        self, action: str, target: str = "", hwnd: int | None = None
    ) -> dict[str, Any]:
        """Execute a window management action (focus, minimize, maximize, close, snap, desktop)."""
        res = await asyncio.to_thread(self.window_manager.window_action, action, target, hwnd)
        if self.event_bus is not None:
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SYSTEM_STATUS,
                    source="os_control",
                    payload={
                        "action": f"window_{action}",
                        "success": bool(res.get("success", False)),
                        "message": str(res.get("message") or ""),
                        "data": res,
                    },
                )
            )
        return res

    async def system_status(self) -> dict[str, Any]:
        """Collect battery, audio volume, brightness, and window count."""
        battery, volume, brightness, windows = await asyncio.gather(
            asyncio.to_thread(self.system_controls.battery_status),
            asyncio.to_thread(self.system_controls.get_volume),
            asyncio.to_thread(self.system_controls.get_brightness),
            asyncio.to_thread(self.window_manager.list_windows),
        )
        status = {
            "battery": battery,
            "volume": volume,
            "brightness": brightness,
            "window_count": len(windows),
            "state": self.state_machine.state.value if self.state_machine else None,
        }
        if self.event_bus is not None:
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SYSTEM_STATUS,
                    source="os_control",
                    payload={"action": "system_status", "success": True, "data": status},
                )
            )
        return status
