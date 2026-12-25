"""Feature 2 — Multi-Camera 2x2 Grid & Local YOLOv8n Watchdog."""

from __future__ import annotations

import asyncio
import base64
import logging
import threading
import time
from typing import Any, AsyncIterator

from ..config import Settings
from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm
from ..state_machine import JarvisState, StateMachine

logger = logging.getLogger(__name__)


class CameraWatchdog:
    """Manages multi-camera OpenCV capture, 2x2 MJPEG grid, and YOLOv8n anomaly watchdog."""

    def __init__(
        self,
        settings: Settings,
        state_machine: StateMachine,
        event_bus: EventBus,
        db: Database,
        swarm: OpenRouterSwarm,
        fps: float = 5.0,
        motion_threshold: float = 25.0,
        anomaly_cooldown_s: float = 10.0,
    ) -> None:
        self.settings = settings
        self.state_machine = state_machine
        self.event_bus = event_bus
        self.db = db
        self.swarm = swarm
        self.fps = max(0.5, float(fps))
        self.motion_threshold = motion_threshold
        self.anomaly_cooldown_s = anomaly_cooldown_s

        self._captures: dict[str, Any] = {}
        self._latest_frames: dict[str, Any] = {}
        self._prev_gray: dict[str, Any] = {}
        self._fail_counts: dict[str, int] = {}
        self._last_anomaly_ts: dict[str, float] = {}
        self._yolo_model: Any = None
        self._yolo_attempted = False
        self._face_cascade: Any = None
        self._face_cascade_attempted = False
        self._last_gaze_ts: float = 0.0
        self._pending_gaze: dict[str, Any] | None = None
        self._stream_clients: int = 0
        self._cap_lock = threading.Lock()
        self._running = False
        self._task: asyncio.Task[None] | None = None

        # Immediately release all VideoCapture handles (turning off LEDs) on Hard Mute.
        self.state_machine.register_mute_hook(self._on_hard_mute)

    async def _on_hard_mute(self) -> None:
        await asyncio.to_thread(self.release_all)

    @property
    def is_running(self) -> bool:
        """Whether the background capture/watchdog loop is running."""
        return self._running

    def _release_captures_only(self) -> None:
        with self._cap_lock:
            captures = list(self._captures.values())
            self._captures.clear()
            self._latest_frames.clear()
            self._prev_gray.clear()
            self._fail_counts.clear()

        for cap in captures:
            try:
                cap.release()
            except Exception as exc:  # pragma: no cover - defensive hardware cleanup
                logger.debug("Error releasing VideoCapture: %s", exc)

    def release_all(self) -> None:
        """Immediately release every cv2.VideoCapture handle and clear cached frames."""
        self._running = False
        self._release_captures_only()

    async def start(self) -> None:
        """Start the multi-camera capture and anomaly watchdog loop."""
        if self.state_machine.is_muted:
            logger.info("CameraWatchdog.start() skipped: system is MUTED.")
            return
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(
            self._watchdog_loop(), name="jarvis-camera-watchdog"
        )

    async def stop(self) -> None:
        """Stop the watchdog loop and release all camera handles."""
        self._running = False
        task = self._task
        self._task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
        await asyncio.to_thread(self.release_all)

    def _open_captures_sync(self, cv2_mod: Any) -> None:
        if self.state_machine.is_muted:
            return
        with self._cap_lock:
            for src in self.settings.camera_sources[:4]:
                key = str(src)
                if key in self._captures:
                    continue
                try:
                    cap = cv2_mod.VideoCapture(src)
                    if cap is not None and cap.isOpened():
                        self._captures[key] = cap
                    elif cap is not None:
                        cap.release()
                except Exception as exc:
                    logger.debug("Failed to open camera %s: %s", key, exc)

    def _read_frames_sync(self, cv2_mod: Any) -> dict[str, Any]:
        if self.state_machine.is_muted:
            return {}
        self._open_captures_sync(cv2_mod)
        frames: dict[str, Any] = {}
        stale_caps: list[Any] = []
        with self._cap_lock:
            for key, cap in list(self._captures.items()):
                try:
                    ok, frame = cap.read()
                    if ok and frame is not None:
                        self._fail_counts[key] = 0
                        self._latest_frames[key] = frame
                        frames[key] = frame
                    else:
                        fails = self._fail_counts.get(key, 0) + 1
                        self._fail_counts[key] = fails
                        if fails >= 5:
                            logger.warning("Dropping stale camera capture %s after %d failed reads.", key, fails)
                            stale = self._captures.pop(key, None)
                            self._latest_frames.pop(key, None)
                            self._prev_gray.pop(key, None)
                            self._fail_counts.pop(key, None)
                            if stale is not None:
                                stale_caps.append(stale)
                except Exception as exc:
                    logger.debug("Camera read failed for %s: %s", key, exc)
                    fails = self._fail_counts.get(key, 0) + 1
                    self._fail_counts[key] = fails
                    if fails >= 5:
                        stale = self._captures.pop(key, None)
                        self._latest_frames.pop(key, None)
                        self._prev_gray.pop(key, None)
                        self._fail_counts.pop(key, None)
                        if stale is not None:
                            stale_caps.append(stale)
        for stale in stale_caps:
            try:
                stale.release()
            except Exception:
                pass
        return frames

    def _get_yolo(self) -> Any:
        if self._yolo_attempted:
            return self._yolo_model
        self._yolo_attempted = True
        try:
            from ultralytics import YOLO  # type: ignore[import-not-found]

            self._yolo_model = YOLO("yolov8n.pt")
        except Exception as exc:
            logger.info("YOLOv8n unavailable; using motion-diff watchdog only (%s).", exc)
            self._yolo_model = None
        return self._yolo_model

    def _get_face_cascade(self, cv2_mod: Any) -> Any:
        if self._face_cascade_attempted:
            return self._face_cascade
        self._face_cascade_attempted = True
        try:
            cascades_dir = getattr(getattr(cv2_mod, "data", None), "haarcascades", "")
            if not cascades_dir:
                return None
            cascade = cv2_mod.CascadeClassifier(
                cascades_dir + "haarcascade_frontalface_default.xml"
            )
            if cascade is not None and not cascade.empty():
                self._face_cascade = cascade
        except Exception as exc:
            logger.debug("Haar cascade face detector unavailable: %s", exc)
            self._face_cascade = None
        return self._face_cascade

    def _detect_face_gaze_sync(
        self, cv2_mod: Any, gray_raw: Any, frame_shape: tuple[int, ...]
    ) -> dict[str, Any] | None:
        """Detect largest frontal face and return mirrored normalized gaze_target (-1..1)."""
        cascade = self._get_face_cascade(cv2_mod)
        if cascade is None or len(frame_shape) < 2:
            return None
        try:
            faces = cascade.detectMultiScale(
                gray_raw, scaleFactor=1.2, minNeighbors=5, minSize=(40, 40)
            )
        except Exception:
            return None
        if faces is None or len(faces) == 0:
            return None

        fx, fy, fw, fh = max(faces, key=lambda b: int(b[2]) * int(b[3]))
        img_h, img_w = int(frame_shape[0]), int(frame_shape[1])
        cx = float(fx) + float(fw) / 2.0
        cy = float(fy) + float(fh) / 2.0
        gx = max(-1.0, min(1.0, 1.0 - 2.0 * (cx / max(img_w, 1))))
        gy = max(-1.0, min(1.0, 1.0 - 2.0 * (cy / max(img_h, 1))))
        return {"x": round(gx, 3), "y": round(gy, 3), "detected": True}

    async def _maybe_emit_gaze(self, gaze: dict[str, Any] | None) -> None:
        if gaze is None or self.state_machine.is_muted:
            return
        now = time.monotonic()
        if now - self._last_gaze_ts < 0.1:
            return
        self._last_gaze_ts = now
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="cameras",
                payload={"gaze_target": gaze},
            )
        )

    def _detect_motion_and_objects_sync(
        self, cv2_mod: Any, key: str, frame: Any
    ) -> tuple[float, list[dict[str, Any]], bytes]:
        """Compute motion score, face gaze target, optional YOLO detections, and JPEG bytes."""
        gray_raw = cv2_mod.cvtColor(frame, cv2_mod.COLOR_BGR2GRAY)
        gaze = self._detect_face_gaze_sync(cv2_mod, gray_raw, frame.shape)
        if gaze is not None:
            self._pending_gaze = gaze

        gray = cv2_mod.GaussianBlur(gray_raw, (15, 15), 0)

        motion_score = 0.0
        with self._cap_lock:
            prev = self._prev_gray.get(key)
            if prev is not None and prev.shape == gray.shape:
                diff = cv2_mod.absdiff(prev, gray)
                motion_score = float(diff.mean())
            self._prev_gray[key] = gray

        detections: list[dict[str, Any]] = []
        yolo = self._get_yolo()
        if yolo is not None and motion_score >= self.motion_threshold * 0.5:
            try:
                results = yolo.predict(frame, verbose=False)
                for res in results:
                    boxes = getattr(res, "boxes", None)
                    names = getattr(res, "names", {})
                    if boxes is None:
                        continue
                    for box in boxes:
                        conf = float(box.conf[0]) if hasattr(box, "conf") else 0.0
                        cls_id = int(box.cls[0]) if hasattr(box, "cls") else -1
                        label = str(names.get(cls_id, cls_id))
                        if conf >= 0.45:
                            detections.append({"label": label, "confidence": conf})
            except Exception as exc:
                logger.debug("YOLO inference skipped: %s", exc)

        ok, buf = cv2_mod.imencode(".jpg", frame)
        jpeg_bytes = buf.tobytes() if ok else b""
        return motion_score, detections, jpeg_bytes

    async def analyze_frame(
        self,
        camera_id: str | int,
        frame_bytes: bytes | None = None,
        detections: list[dict[str, Any]] | None = None,
        motion_score: float = 0.0,
    ) -> dict[str, Any] | None:
        """Escalate a confirmed anomaly to vision swarm, log to DB, and publish event."""
        if self.state_machine.is_muted:
            return None

        dets = detections or []
        is_anomaly = bool(dets) or motion_score >= self.motion_threshold
        if not is_anomaly:
            return None

        key = str(camera_id)
        now = time.monotonic()
        last = self._last_anomaly_ts.get(key, 0.0)
        if now - last < self.anomaly_cooldown_s:
            return None
        self._last_anomaly_ts[key] = now

        top_det = max(dets, key=lambda d: float(d.get("confidence", 0.0)), default=None)
        label = str(top_det["label"]) if top_det else "motion"
        confidence = (
            float(top_det["confidence"])
            if top_det
            else min(1.0, motion_score / max(self.motion_threshold * 2.0, 1.0))
        )

        image_b64 = base64.b64encode(frame_bytes).decode("ascii") if frame_bytes else ""
        prompt = (
            f"Security camera {key} detected anomaly '{label}' "
            f"(confidence={confidence:.2f}, motion={motion_score:.1f}). "
            "Briefly describe what is happening and whether action is needed."
        )
        swarm_resp = await self.swarm.chat(
            tier="vision",
            messages=[{"role": "user", "content": prompt}],
            images=[image_b64] if image_b64 else None,
        )
        if self.state_machine.is_muted:
            return None

        row = await self.db.add_anomaly_event(
            camera_id=key,
            label=label,
            confidence=confidence,
            summary=swarm_resp.content,
            image_b64=image_b64,
        )
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.ANOMALY_DETECTED,
                source="cameras",
                payload={
                    "id": row.get("id"),
                    "camera_id": key,
                    "label": label,
                    "confidence": confidence,
                    "summary": swarm_resp.content,
                    "model": swarm_resp.model,
                },
            )
        )
        return row

    async def _watchdog_loop(self) -> None:
        try:
            import cv2  # type: ignore[import-not-found]
        except ImportError:
            logger.info("opencv-python not installed; CameraWatchdog loop idle.")
            self._running = False
            return

        interval = 1.0 / self.fps
        try:
            while self._running:
                if self.state_machine.is_muted:
                    await asyncio.to_thread(self.release_all)
                    break

                is_active_or_watchdog = self.state_machine.state in (
                    JarvisState.WATCHDOG,
                    JarvisState.ACTIVE,
                )
                if is_active_or_watchdog or self._stream_clients > 0:
                    self._pending_gaze = None
                    frames = await asyncio.to_thread(self._read_frames_sync, cv2)
                    for key, frame in frames.items():
                        motion_score, detections, jpeg_bytes = await asyncio.to_thread(
                            self._detect_motion_and_objects_sync, cv2, key, frame
                        )
                        if is_active_or_watchdog and (
                            detections or motion_score >= self.motion_threshold
                        ):
                            await self.analyze_frame(
                                camera_id=key,
                                frame_bytes=jpeg_bytes,
                                detections=detections,
                                motion_score=motion_score,
                            )
                    await self._maybe_emit_gaze(self._pending_gaze)
                else:
                    await asyncio.to_thread(self._release_captures_only)

                await asyncio.sleep(interval)
        except asyncio.CancelledError:
            return

    def get_stitched_grid_jpeg(self) -> bytes | None:
        """Stitch up to 4 camera feeds into a labeled 2x2 JPEG grid."""
        if self.state_machine.is_muted:
            return None
        try:
            import cv2  # type: ignore[import-not-found]
            import numpy as np  # type: ignore[import-not-found]
        except ImportError:
            return None

        with self._cap_lock:
            snapshot = dict(self._latest_frames)

        if not snapshot:
            return None

        tile_w, tile_h = 320, 240
        tiles: list[Any] = []
        sources = [str(s) for s in self.settings.camera_sources[:4]]
        while len(sources) < 4:
            sources.append(f"slot-{len(sources)}")

        for idx, src in enumerate(sources):
            frame = snapshot.get(src)
            if frame is None:
                tile = np.zeros((tile_h, tile_w, 3), dtype=np.uint8)
                cv2.putText(
                    tile,
                    f"CAM {idx} ({src}): NO SIGNAL",
                    (12, tile_h // 2),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.5,
                    (140, 140, 140),
                    1,
                )
            else:
                tile = cv2.resize(frame, (tile_w, tile_h))
                cv2.putText(
                    tile,
                    f"CAM {idx} ({src})",
                    (10, 24),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.6,
                    (0, 255, 180),
                    2,
                )
            tiles.append(tile)

        top_row = np.hstack((tiles[0], tiles[1]))
        bottom_row = np.hstack((tiles[2], tiles[3]))
        grid = np.vstack((top_row, bottom_row))
        ok, buf = cv2.imencode(".jpg", grid)
        return buf.tobytes() if ok else None

    async def mjpeg_stream(self) -> AsyncIterator[bytes]:
        """Yield multipart MJPEG frames of the 2x2 camera grid."""
        interval = 1.0 / self.fps
        self._stream_clients += 1
        try:
            while not self.state_machine.is_muted:
                jpeg = await asyncio.to_thread(self.get_stitched_grid_jpeg)
                if jpeg is None and not self.state_machine.is_muted:
                    try:
                        import cv2  # type: ignore[import-not-found]
                    except ImportError:
                        cv2 = None
                    if cv2 is not None:
                        frames = await asyncio.to_thread(self._read_frames_sync, cv2)
                        for key, frame in frames.items():
                            await asyncio.to_thread(
                                self._detect_motion_and_objects_sync, cv2, key, frame
                            )
                        await self._maybe_emit_gaze(self._pending_gaze)
                        jpeg = await asyncio.to_thread(self.get_stitched_grid_jpeg)
                if jpeg is not None and not self.state_machine.is_muted:
                    yield (
                        b"--frame\r\n"
                        b"Content-Type: image/jpeg\r\n\r\n" + jpeg + b"\r\n"
                    )
                await asyncio.sleep(interval)
        finally:
            self._stream_clients = max(0, self._stream_clients - 1)
