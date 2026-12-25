"""Tests for backend/jarvis/perception/ (Features 1, 2, 3, 4, 15)."""

from __future__ import annotations

import asyncio
import base64
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from backend.jarvis.config import Settings
from backend.jarvis.db import Database
from backend.jarvis.events import EventBus, EventType, JarvisEvent
from backend.jarvis.llm_swarm import OpenRouterSwarm, SwarmResponse
from backend.jarvis.perception import (
    CameraWatchdog,
    RollingScreenBuffer,
    SpatialGestureController,
    VisualSearchService,
    VoiceLoopManager,
)
from backend.jarvis.state_machine import JarvisState, StateMachine


def test_voice_loop_manager_and_hard_mute(tmp_path: Path) -> None:
    async def _run() -> None:
        bus = EventBus()
        sm = StateMachine(event_bus=bus)
        swarm = OpenRouterSwarm(api_key="")
        swarm.transcribe_audio = AsyncMock(  # type: ignore[method-assign]
            return_value={"text": "Status report", "model": "mock-stt", "fallback": False}
        )
        swarm.synthesize_speech = AsyncMock(  # type: ignore[method-assign]
            return_value={"audio_bytes": b"RIFF-audio", "mime_type": "audio/wav", "fallback": False}
        )

        events: list[JarvisEvent] = []
        bus.subscribe("*", events.append)

        voice = VoiceLoopManager(sm, bus, swarm)
        assert await voice.start() is True
        assert voice.is_running is True

        state = await voice.process_wake_word("jarvis", score=0.95)
        assert state == JarvisState.ACTIVE

        result = await voice.process_audio_chunk(b"pcm-bytes")
        assert result["transcript"] == "Status report"
        assert result["response"]
        assert any(e.event_name() == EventType.VOICE_TRANSCRIPT.value for e in events)
        assert any(e.event_name() == EventType.VOICE_RESPONSE.value for e in events)

        # Hard Mute must immediately stop VoiceLoopManager via registered mute hook.
        await sm.hard_mute("test_mute")
        assert sm.is_muted is True
        assert voice.is_running is False
        muted_res = await voice.process_audio_chunk(b"pcm-bytes")
        assert muted_res["muted"] is True
        await swarm.aclose()

    asyncio.run(_run())


def test_camera_watchdog_anomaly_and_mute_release(tmp_path: Path) -> None:
    async def _run() -> None:
        bus = EventBus()
        sm = StateMachine(event_bus=bus, initial_state=JarvisState.WATCHDOG)
        db = Database(tmp_path / "cam_test.db")
        await db.init()
        swarm = OpenRouterSwarm(api_key="")
        settings = Settings(camera_sources=[0, 1])

        events: list[JarvisEvent] = []
        bus.subscribe(EventType.ANOMALY_DETECTED, events.append)

        cam = CameraWatchdog(settings, sm, bus, db, swarm)

        # Simulate an open VideoCapture handle to verify release_all on Hard Mute.
        class _DummyCap:
            def __init__(self) -> None:
                self.released = False

            def release(self) -> None:
                self.released = True

        dummy_cap = _DummyCap()
        cam._captures["0"] = dummy_cap

        row = await cam.analyze_frame(
            camera_id="0",
            frame_bytes=b"\xff\xd8\xff\xd9",
            detections=[{"label": "person", "confidence": 0.91}],
            motion_score=40.0,
        )
        assert row is not None
        assert row["label"] == "person"
        assert len(events) == 1
        stored = await db.list_anomaly_events()
        assert len(stored) == 1

        # Hard Mute must release every VideoCapture handle.
        await sm.hard_mute("privacy_check")
        assert dummy_cap.released is True
        assert cam.get_stitched_grid_jpeg() is None

        await db.close()
        await swarm.aclose()

    asyncio.run(_run())


def test_visual_search_service_swarm_fallback() -> None:
    async def _run() -> None:
        bus = EventBus()
        settings = Settings(serpapi_api_key="")
        swarm = OpenRouterSwarm(api_key="")
        swarm.chat = AsyncMock(  # type: ignore[method-assign]
            return_value=SwarmResponse(
                content="Sony WH-1000XM5 headphones, ~$349.",
                model="nvidia/nemotron-3.5-super-vl:free",
                tier="vision",
            )
        )

        lens = VisualSearchService(settings, swarm, bus)
        img_bytes = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+ip1sAAAAASUVORK5CYII="
        )
        res = await lens.search_image(image_bytes=img_bytes, query="What headphones are these?")
        assert res["provider"] == "swarm_vision"
        assert "Sony" in res["summary"]

        with pytest.raises(ValueError):
            await lens.search_image()
        await swarm.aclose()

    asyncio.run(_run())


def test_rolling_screen_buffer_and_hard_mute() -> None:
    async def _run() -> None:
        bus = EventBus()
        sm = StateMachine(event_bus=bus, initial_state=JarvisState.ACTIVE)
        swarm = OpenRouterSwarm(api_key="")
        buf = RollingScreenBuffer(sm, max_frames=5, fps=0.5)

        for i in range(6):
            buf.push_frame(f"frame_{i}", width=1280, height=720)

        latest = buf.get_latest_frames(n=3)
        assert [f["image_b64"] for f in latest] == ["frame_3", "frame_4", "frame_5"]

        summary = await buf.summarize_context(swarm, question="What am I coding?")
        assert summary["frames_used"] == 3
        assert summary["summary"]

        # Hard Mute clears buffer and blocks further reads.
        await sm.hard_mute("screen_privacy")
        assert buf.get_latest_frames(n=3) == []
        muted_summary = await buf.summarize_context(swarm)
        assert muted_summary["muted"] is True
        await swarm.aclose()

    asyncio.run(_run())


def test_spatial_gesture_controller() -> None:
    async def _run() -> None:
        bus = EventBus()
        sm = StateMachine(event_bus=bus, initial_state=JarvisState.ACTIVE)
        ctrl = SpatialGestureController(sm, bus)

        events: list[JarvisEvent] = []
        bus.subscribe("*", events.append)

        focus_res = await ctrl.process_landmarks("point_monitor", monitor_index=1)
        assert focus_res["handled"] is True
        assert focus_res["monitor_index"] == 1
        assert any(e.event_name() == "hud_focus_monitor" for e in events)

        drag_res = await ctrl.process_landmarks("pinch_drag", delta=(0.35, -0.1))
        assert drag_res["handled"] is True
        assert drag_res["direction"] == "next"
        assert any(e.event_name() == "hud_panel_switch" for e in events)

        mute_res = await ctrl.process_landmarks("flat_palm")
        assert mute_res["handled"] is True
        assert sm.is_muted is True

    asyncio.run(_run())


def test_camera_face_gaze_detection_and_throttled_event(tmp_path: Path) -> None:
    async def _run() -> None:
        bus = EventBus()
        sm = StateMachine(event_bus=bus, initial_state=JarvisState.ACTIVE)
        db = Database(tmp_path / "gaze_test.db")
        await db.init()
        swarm = OpenRouterSwarm(api_key="")
        settings = Settings(camera_sources=[0])

        events: list[JarvisEvent] = []
        bus.subscribe(EventType.SYSTEM_STATUS, events.append)

        cam = CameraWatchdog(settings, sm, bus, db, swarm)

        class _FakeCascade:
            def empty(self) -> bool:
                return False

            def detectMultiScale(self, *_args, **_kwargs):
                # Face centered at x=160, y=120 in a 640x480 frame
                return [(110, 70, 100, 100)]

        cam._face_cascade_attempted = True
        cam._face_cascade = _FakeCascade()

        class _FakeCv2:
            @staticmethod
            def cvtColor(frame, _code):
                return frame

            COLOR_BGR2GRAY = 6

        gaze = cam._detect_face_gaze_sync(_FakeCv2(), gray_raw=None, frame_shape=(480, 640, 3))
        assert gaze is not None
        assert gaze["detected"] is True
        # cx=160 / 640 = 0.25 -> mirrored x = 1 - 2*0.25 = 0.5
        assert gaze["x"] == pytest.approx(0.5)
        assert gaze["y"] == pytest.approx(0.5)

        await cam._maybe_emit_gaze(gaze)
        await cam._maybe_emit_gaze(gaze)  # throttled within 100ms
        assert len(events) == 1
        assert events[0].payload["gaze_target"] == gaze

        await db.close()
        await swarm.aclose()

    asyncio.run(_run())
