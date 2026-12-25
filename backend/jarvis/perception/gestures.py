"""Feature 15 — Spatial Gesture & Gaze Control."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..events import EventBus, JarvisEvent
from ..state_machine import JarvisState, StateMachine

logger = logging.getLogger(__name__)


class SpatialGestureController:
    """Processes MediaPipe hand/face landmarks or deterministic gesture events."""

    def __init__(
        self,
        state_machine: StateMachine,
        event_bus: EventBus,
    ) -> None:
        self.state_machine = state_machine
        self.event_bus = event_bus
        self._mp_hands: Any = None
        self._mp_face_mesh: Any = None
        self._mp_initialized = False

    def _ensure_mediapipe(self) -> bool:
        if self._mp_initialized:
            return self._mp_hands is not None
        self._mp_initialized = True
        try:
            import mediapipe as mp  # type: ignore[import-not-found]

            self._mp_hands = mp.solutions.hands.Hands(
                static_image_mode=False,
                max_num_hands=1,
                min_detection_confidence=0.6,
            )
            self._mp_face_mesh = mp.solutions.face_mesh.FaceMesh(
                static_image_mode=False,
                max_num_faces=1,
                refine_landmarks=True,
                min_detection_confidence=0.6,
            )
            return True
        except Exception as exc:
            logger.info("MediaPipe unavailable; using deterministic landmark API (%s).", exc)
            self._mp_hands = None
            self._mp_face_mesh = None
            return False

    def close(self) -> None:
        """Release MediaPipe Hands and FaceMesh resources if initialized."""
        for attr in ("_mp_hands", "_mp_face_mesh"):
            obj = getattr(self, attr, None)
            setattr(self, attr, None)
            if obj is not None:
                close_fn = getattr(obj, "close", None)
                if callable(close_fn):
                    try:
                        close_fn()
                    except Exception as exc:  # pragma: no cover
                        logger.debug("Error closing %s: %s", attr, exc)
        self._mp_initialized = False

    def _classify_frame_sync(self, frame_rgb: Any) -> dict[str, Any] | None:
        if not self._ensure_mediapipe() or self._mp_hands is None:
            return None

        hands_res = self._mp_hands.process(frame_rgb)
        if not hands_res or not getattr(hands_res, "multi_hand_landmarks", None):
            return None

        lm = hands_res.multi_hand_landmarks[0].landmark
        # Simple geometric heuristics on MediaPipe 21-point hand landmarks:
        # Tips: thumb=4, index=8, middle=12, ring=16, pinky=20
        index_up = lm[8].y < lm[6].y
        middle_up = lm[12].y < lm[10].y
        ring_up = lm[16].y < lm[14].y
        pinky_up = lm[20].y < lm[18].y

        pinch_dist = ((lm[4].x - lm[8].x) ** 2 + (lm[4].y - lm[8].y) ** 2) ** 0.5
        if pinch_dist < 0.045:
            return {
                "gesture_name": "pinch_drag",
                "delta": (round(float(lm[8].x - 0.5), 3), round(float(lm[8].y - 0.5), 3)),
            }

        if index_up and middle_up and ring_up and pinky_up:
            return {"gesture_name": "flat_palm"}

        if index_up and not middle_up and not ring_up and not pinky_up:
            monitor_idx = 0 if lm[8].x < 0.5 else 1
            return {"gesture_name": "point_monitor", "monitor_index": monitor_idx}

        return None

    async def process_frame(self, frame_rgb: Any) -> dict[str, Any] | None:
        """Analyze a video frame with MediaPipe during ACTIVE mode."""
        if self.state_machine.state != JarvisState.ACTIVE:
            return None
        detected = await asyncio.to_thread(self._classify_frame_sync, frame_rgb)
        if not detected:
            return None
        return await self.process_landmarks(**detected)

    async def process_landmarks(
        self,
        gesture_name: str,
        monitor_index: int | None = None,
        delta: tuple[float, float] | dict[str, float] | None = None,
        gaze_target: int | None = None,
    ) -> dict[str, Any]:
        """Dispatch a recognized gesture to StateMachine or HUD EventBus."""
        name = gesture_name.strip().lower()

        if name == "flat_palm":
            new_state = await self.state_machine.hard_mute("gesture_flat_palm")
            return {
                "handled": True,
                "gesture": "flat_palm",
                "state": new_state.value,
            }

        if self.state_machine.is_muted:
            return {
                "handled": False,
                "gesture": name,
                "reason": "muted",
            }

        if name == "point_monitor":
            target = monitor_index if monitor_index is not None else (gaze_target or 0)
            await self.event_bus.publish(
                JarvisEvent(
                    type="hud_focus_monitor",
                    source="gestures",
                    payload={
                        "gesture": "point_monitor",
                        "monitor_index": int(target),
                        "gaze_target": gaze_target,
                    },
                )
            )
            return {
                "handled": True,
                "gesture": "point_monitor",
                "monitor_index": int(target),
            }

        if name == "pinch_drag":
            dx = 0.0
            dy = 0.0
            if isinstance(delta, (tuple, list)) and len(delta) >= 2:
                dx, dy = float(delta[0]), float(delta[1])
            elif isinstance(delta, dict):
                dx = float(delta.get("dx", delta.get("x", 0.0)))
                dy = float(delta.get("dy", delta.get("y", 0.0)))

            direction = "next" if dx >= 0 else "prev"
            await self.event_bus.publish(
                JarvisEvent(
                    type="hud_panel_switch",
                    source="gestures",
                    payload={
                        "gesture": "pinch_drag",
                        "dx": dx,
                        "dy": dy,
                        "direction": direction,
                    },
                )
            )
            return {
                "handled": True,
                "gesture": "pinch_drag",
                "dx": dx,
                "dy": dy,
                "direction": direction,
            }

        return {"handled": False, "gesture": name, "reason": "unknown_gesture"}
