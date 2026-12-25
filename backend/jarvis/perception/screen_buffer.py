"""Feature 4 — Rolling Screen Context Ring Buffer."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from collections import deque
from datetime import datetime, timezone
from typing import Any

from ..llm_swarm import OpenRouterSwarm
from ..state_machine import JarvisState, StateMachine

logger = logging.getLogger(__name__)


def _capture_screen_sync() -> dict[str, Any] | None:
    """Capture primary monitor via mss + PIL and return base64 JPEG frame dict."""
    try:
        import mss  # type: ignore[import-not-found]
        from PIL import Image  # type: ignore[import-not-found]
    except ImportError:
        return None

    try:
        with mss.mss() as sct:
            monitor = sct.monitors[1] if len(sct.monitors) > 1 else sct.monitors[0]
            shot = sct.grab(monitor)
            img = Image.frombytes("RGB", shot.size, shot.rgb)
            img.thumbnail((1280, 720))
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=70)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            return {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "image_b64": b64,
                "width": img.width,
                "height": img.height,
            }
    except Exception as exc:
        logger.debug("Screen capture failed: %s", exc)
        return None


class RollingScreenBuffer:
    """Maintains a ring buffer of recent screen frames during ACTIVE mode."""

    def __init__(
        self,
        state_machine: StateMachine,
        max_frames: int = 30,
        fps: float = 0.5,
    ) -> None:
        self.state_machine = state_machine
        self.max_frames = max(1, int(max_frames))
        self.fps = max(0.1, float(fps))
        self._frames: deque[dict[str, Any]] = deque(maxlen=self.max_frames)
        self._running = False
        self._task: asyncio.Task[None] | None = None

        # Clear and pause screen buffer immediately on Hard Mute.
        self.state_machine.register_mute_hook(self.clear)

    @property
    def is_running(self) -> bool:
        """Whether the background screen capture loop is running."""
        return self._running

    def clear(self) -> None:
        """Clear all buffered screen frames (invoked on Hard Mute)."""
        self._frames.clear()

    def push_frame(
        self, image_b64: str, width: int = 0, height: int = 0
    ) -> dict[str, Any] | None:
        """Append a base64 JPEG frame to the ring buffer unless muted."""
        if self.state_machine.is_muted:
            return None
        frame = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "image_b64": image_b64,
            "width": width,
            "height": height,
        }
        self._frames.append(frame)
        return frame

    def get_latest_frames(self, n: int = 3) -> list[dict[str, Any]]:
        """Return up to the latest n buffered frames (empty when MUTED)."""
        if self.state_machine.is_muted or n <= 0:
            return []
        if not self._frames:
            return []
        return list(self._frames)[-n:]

    async def start(self) -> None:
        """Start periodic screen capture while in ACTIVE mode."""
        if self.state_machine.is_muted:
            logger.info("RollingScreenBuffer.start() skipped: system is MUTED.")
            return
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(
            self._capture_loop(), name="jarvis-screen-buffer"
        )

    async def stop(self) -> None:
        """Stop background screen capture."""
        self._running = False
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    async def _capture_loop(self) -> None:
        interval = 1.0 / self.fps
        try:
            while self._running:
                if self.state_machine.is_muted:
                    self.clear()
                elif self.state_machine.state == JarvisState.ACTIVE:
                    frame = await asyncio.to_thread(_capture_screen_sync)
                    if frame is not None and not self.state_machine.is_muted:
                        self._frames.append(frame)
                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return

    async def summarize_context(
        self,
        swarm: OpenRouterSwarm,
        question: str = "What is currently on the user's screen?",
        n_frames: int = 3,
    ) -> dict[str, Any]:
        """Summarize the latest screen frames using the vision swarm."""
        if self.state_machine.is_muted:
            return {
                "muted": True,
                "summary": "",
                "frames_used": 0,
                "model": "",
                "fallback": False,
            }

        frames = self.get_latest_frames(n=n_frames)
        images = [f["image_b64"] for f in frames if f.get("image_b64")]
        resp = await swarm.chat(
            tier="vision",
            messages=[{"role": "user", "content": question}],
            images=images or None,
        )
        return {
            "muted": False,
            "summary": resp.content,
            "frames_used": len(images),
            "model": resp.model,
            "fallback": resp.fallback,
        }
