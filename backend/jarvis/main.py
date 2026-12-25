"""FastAPI application entrypoint and runtime container for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
import hmac
import json
import logging
from typing import Any, Literal

from fastapi import (
    Body,
    FastAPI,
    HTTPException,
    Query,
    Request,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from .analytics import ScoreTrendEngine
from .browser import ChromeExtensionBridge, ChromeTakeoverAgent, TriageEngine
from .config import Settings, get_settings
from .connectors import ConnectorHub
from .db import Database
from .events import ConnectionManager, EventBus, EventType, JarvisEvent
from .llm_swarm import OpenRouterSwarm
from .memory import MemoryLayer
from .moonshots import (
    AnticipationEngine,
    ClipboardMemory,
    FocusGuardian,
    MeetingCopilot,
    OvernightSprintManager,
    PhoneContinuityHub,
    PulseWatcher,
    SkillForge,
)
from .os_control import OSControlService
from .perception import (
    CameraWatchdog,
    RollingScreenBuffer,
    SpatialGestureController,
    VisualSearchService,
    VoiceLoopManager,
)
from .state_machine import JarvisState, StateMachine
from .swarm import (
    AdversarialCritic,
    CrashDebugger,
    SwarmOrchestrator,
    SwarmWatchdog,
    VisualQALoop,
)

logger = logging.getLogger(__name__)


class JarvisRuntime:
    """Container holding all initialized J.A.R.V.I.S. spine, perception, swarm, and moonshot services."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

        # Spine
        self.db = Database(self.settings.db_path)
        self.connection_manager = ConnectionManager()
        self.event_bus = EventBus(connection_manager=self.connection_manager)
        self.state_machine = StateMachine(
            event_bus=self.event_bus,
            initial_state=JarvisState.IDLE,
            enable_hotkey=False,
        )
        self.swarm = OpenRouterSwarm(
            api_key=self.settings.openrouter_api_key,
            base_url=self.settings.openrouter_base_url,
            gemini_api_key=self.settings.gemini_api_key,
        )
        self.memory = MemoryLayer(
            db=self.db,
            mem0_api_key=self.settings.mem0_api_key,
        )

        # Perception
        self.voice = VoiceLoopManager(
            state_machine=self.state_machine,
            event_bus=self.event_bus,
            swarm=self.swarm,
        )
        self.cameras = CameraWatchdog(
            settings=self.settings,
            state_machine=self.state_machine,
            event_bus=self.event_bus,
            db=self.db,
            swarm=self.swarm,
        )
        self.lens = VisualSearchService(
            settings=self.settings,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )
        self.screen_buffer = RollingScreenBuffer(state_machine=self.state_machine)
        self.gestures = SpatialGestureController(
            state_machine=self.state_machine,
            event_bus=self.event_bus,
        )

        # Browser & Analytics
        self.browser = ChromeTakeoverAgent(
            settings=self.settings,
            event_bus=self.event_bus,
            swarm=self.swarm,
        )
        self.extension_bridge = ChromeExtensionBridge()
        self.focus_guardian = FocusGuardian(
            state_machine=self.state_machine,
            event_bus=self.event_bus,
        )
        self.triage = TriageEngine(
            db=self.db,
            memory=self.memory,
            swarm=self.swarm,
            event_bus=self.event_bus,
            focus_guardian=self.focus_guardian,
        )
        self.score_engine = ScoreTrendEngine(
            db=self.db,
            memory=self.memory,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )

        # Engineering Swarm
        self.swarm_orchestrator = SwarmOrchestrator(
            settings=self.settings,
            db=self.db,
            event_bus=self.event_bus,
        )
        self.swarm_watchdog = SwarmWatchdog(db=self.db, event_bus=self.event_bus)
        self.visual_qa = VisualQALoop(
            settings=self.settings,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )
        self.critic = AdversarialCritic(swarm=self.swarm, event_bus=self.event_bus)
        self.crash_debugger = CrashDebugger(swarm=self.swarm, event_bus=self.event_bus)

        # Moonshots & Connectors / OS Control
        self.connectors = ConnectorHub(
            settings=self.settings,
            event_bus=self.event_bus,
        )
        self.os_control = OSControlService(
            state_machine=self.state_machine,
            event_bus=self.event_bus,
            swarm=self.swarm,
        )
        self.skill_forge = SkillForge(
            settings=self.settings,
            db=self.db,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )
        self.anticipation = AnticipationEngine(
            db=self.db,
            memory=self.memory,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )
        self.overnight_sprint = OvernightSprintManager(
            db=self.db,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )
        self.meeting_copilot = MeetingCopilot(
            db=self.db,
            swarm=self.swarm,
            event_bus=self.event_bus,
        )
        self.phone_hub = PhoneContinuityHub(
            db=self.db,
            event_bus=self.event_bus,
            swarm=self.swarm,
            focus_guardian=self.focus_guardian,
            camera_watchdog=self.cameras,
        )
        self.pulse_watcher = PulseWatcher(
            db=self.db,
            swarm=self.swarm,
            event_bus=self.event_bus,
            focus_guardian=self.focus_guardian,
            fetcher=self.connectors.markets.fetch_target_value
            if self.connectors.markets
            else None,
        )
        self.clipboard_memory = ClipboardMemory(db=self.db, event_bus=self.event_bus)

    async def start(self) -> None:
        """Initialize persistence and start background perception services if not muted."""
        await self.db.init()
        if self.settings.enable_hotkey:
            self.state_machine.start_hotkey_listener(asyncio.get_running_loop())
        if not self.state_machine.is_muted:
            await self.voice.start()
            await self.cameras.start()
            await self.screen_buffer.start()

    async def stop(self) -> None:
        """Gracefully stop background services, swarm processes, HTTP clients, and SQLite."""
        self.state_machine.stop_hotkey_listener()
        await self.swarm_orchestrator.stop_all()
        await self.voice.stop()
        await self.cameras.stop()
        await self.screen_buffer.stop()
        await asyncio.to_thread(self.gestures.close)
        await self.connection_manager.close_all(code=1000, reason="Server shutdown")
        await self.connectors.aclose()
        await self.swarm.aclose()
        await self.db.close()

    def state_snapshot(self) -> dict[str, Any]:
        """Return a serializable snapshot of runtime state and focus mode."""
        return {
            "state": self.state_machine.state.value,
            "last_reason": self.state_machine.last_reason,
            "updated_at": self.state_machine.updated_at.isoformat(),
            "focus_mode": self.focus_guardian.is_active,
        }


# ---------------------------------------------------------------------------
# Pydantic Request Models
# ---------------------------------------------------------------------------


class StateTransitionRequest(BaseModel):
    state: JarvisState
    reason: str = ""


class ReasonRequest(BaseModel):
    reason: str = ""


class ChatRequest(BaseModel):
    message: str | None = None
    messages: list[dict[str, Any]] | None = None
    tier: str = "master"
    include_memory: bool = True
    include_screen: bool = False
    user_id: str = "default"
    temperature: float = 0.3
    max_tokens: int = 1024
    json_mode: bool = False


class VoiceTurnRequest(BaseModel):
    text: str | None = None
    audio_b64: str | None = None
    mime_type: str = "audio/wav"
    system_prompt: str | None = None
    wake: bool = False


class CameraAnalyzeRequest(BaseModel):
    camera_id: str | int = "0"
    image_b64: str | None = None
    detections: list[dict[str, Any]] | None = None
    motion_score: float = 0.0


class LensSearchRequest(BaseModel):
    image_b64: str | None = None
    image_url: str | None = None
    query: str = "What is this?"
    crop_box: list[int] | None = None


class ScreenSummarizeRequest(BaseModel):
    question: str = "What is currently on the user's screen?"
    n_frames: int = 3


class GestureEventRequest(BaseModel):
    gesture_name: str
    monitor_index: int | None = None
    delta: tuple[float, float] | dict[str, float] | None = None
    gaze_target: int | None = None


class BrowserTaskRequest(BaseModel):
    goal: str
    start_url: str | None = None
    max_steps: int = 15


class BrowserOpenRequest(BaseModel):
    url: str


class OpenLoopCreateRequest(BaseModel):
    source: str
    title: str
    sender: str = ""
    summary: str = ""
    priority: Literal["P1", "P2", "P3", "P4", "P5"] = "P3"
    status: Literal["open", "done", "dismissed"] = "open"
    due_at: str | None = None
    raw_payload: dict[str, Any] | str = "{}"


class OpenLoopUpdateRequest(BaseModel):
    title: str | None = None
    summary: str | None = None
    priority: Literal["P1", "P2", "P3", "P4", "P5"] | None = None
    status: Literal["open", "done", "dismissed"] | None = None
    due_at: str | None = None


class MetricCreateRequest(BaseModel):
    category: str
    name: str
    value: float
    unit: str = ""
    notes: str = ""


class MemoryCreateRequest(BaseModel):
    text: str
    user_id: str = "default"
    metadata: dict[str, Any] | None = None


class SwarmSpawnRequest(BaseModel):
    tasks: list[str]
    command_template: str | None = None


class VisualQARequest(BaseModel):
    url: str = "http://localhost:3000"


class CriticRequest(BaseModel):
    diff_text: str | None = None


class CrashDebugRequest(BaseModel):
    trace_text: str
    source_command: str = "uvicorn"


class ToolForgeRequest(BaseModel):
    name: str
    description: str = ""
    target_url: str | None = None
    code: str | None = None


class ToolExecuteRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


class RoutineCreateRequest(BaseModel):
    title: str
    cron_or_time: str
    action_type: str
    payload: dict[str, Any] = Field(default_factory=dict)


class SprintStartRequest(BaseModel):
    goal: str
    max_iterations: int = 5
    branch: str = "jarvis/overnight-sprint"


class MeetingStartRequest(BaseModel):
    title: str = "Live Session"


class MeetingChunkRequest(BaseModel):
    speaker: str = "Speaker"
    text: str


class PhoneNotifyRequest(BaseModel):
    app_name: str
    title: str = ""
    body: str = ""
    sender: str = ""


class PhoneCameraRequest(BaseModel):
    rtsp_url: str
    label: str = "CAM 2"


class PhoneCommandRequest(BaseModel):
    command: str
    payload: dict[str, Any] = Field(default_factory=dict)


class FocusModeRequest(BaseModel):
    active: bool
    reason: str = "deep_work"


class PulseRuleCreateRequest(BaseModel):
    name: str
    kind: str
    target: str
    condition: str


class PulseEvaluateRequest(BaseModel):
    rule_id: int
    current_value: str


class ClipboardCaptureRequest(BaseModel):
    content: str
    kind: str | None = None
    tags: list[str] | None = None


class NtfyRequest(BaseModel):
    topic: str
    message: str
    title: str = "J.A.R.V.I.S."
    priority: int = 3
    actions: list[dict[str, Any]] | None = None
    base_url: str = "https://ntfy.sh"


class ExtensionCommandRequest(BaseModel):
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    timeout: float = Field(default=10.0, gt=0.0, le=120.0)


class OSCommandRequest(BaseModel):
    text: str


class OSOperateRequest(BaseModel):
    instruction: str
    max_steps: int = 3


class OSWindowRequest(BaseModel):
    action: str
    target: str = ""
    hwnd: int | None = None


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _decode_b64_optional(raw: str | None) -> bytes | None:
    if not raw:
        return None
    payload = raw.split(",", 1)[1] if "," in raw and raw.startswith("data:") else raw
    try:
        return base64.b64decode(payload)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid base64 payload: {exc}") from exc


def _rt(app: FastAPI) -> JarvisRuntime:
    return app.state.jarvis


# ---------------------------------------------------------------------------
# App Factory & Routes
# ---------------------------------------------------------------------------


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the PROJECT J.A.R.V.I.S. FastAPI application."""
    resolved_settings = settings or get_settings()
    runtime = JarvisRuntime(settings=resolved_settings)

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI):
        fastapi_app.state.jarvis = runtime
        await runtime.start()
        try:
            yield
        finally:
            await runtime.stop()

    fastapi_app = FastAPI(
        title="PROJECT J.A.R.V.I.S.",
        version="0.1.0",
        description="Local-first AI Operating System & Multi-Agent Engineering Hub",
        lifespan=lifespan,
    )
    fastapi_app.state.jarvis = runtime

    @fastapi_app.middleware("http")
    async def local_auth_middleware(request: Request, call_next: Any) -> Any:
        expected = resolved_settings.api_token.strip()
        if expected and request.method in {"POST", "PUT", "PATCH", "DELETE"}:
            provided = request.headers.get("X-Jarvis-Token", "").strip()
            if not provided:
                auth_header = request.headers.get("Authorization", "").strip()
                if auth_header.lower().startswith("bearer "):
                    provided = auth_header[7:].strip()
            if not hmac.compare_digest(provided, expected):
                return JSONResponse(status_code=401, content={"detail": "Unauthorized"})
        return await call_next(request)

    fastapi_app.add_middleware(
        CORSMiddleware,
        allow_origins=[
            "http://localhost:3000",
            "http://127.0.0.1:3000",
        ],
        allow_origin_regex=r"^chrome-extension://.*$",
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # ------------------------------------------------------------------
    # Health & State Machine
    # ------------------------------------------------------------------
    @fastapi_app.get("/health")
    async def health() -> dict[str, Any]:
        rt = _rt(fastapi_app)
        db_ok = True
        try:
            await rt.db.execute("SELECT 1")
        except Exception:
            db_ok = False
        return {
            "status": "ok" if db_ok else "degraded",
            "state": rt.state_machine.state.value,
            "db_ok": db_ok,
            "active_ws_connections": rt.connection_manager.connection_count(),
            "services": {
                "voice_running": rt.voice.is_running,
                "cameras_running": rt.cameras.is_running,
                "screen_buffer_running": rt.screen_buffer.is_running,
                "focus_mode": rt.focus_guardian.is_active,
                "memory_backend": rt.memory.backend_mode,
            },
        }

    @fastapi_app.get("/api/state")
    async def get_state() -> dict[str, Any]:
        return _rt(fastapi_app).state_snapshot()

    @fastapi_app.post("/api/state")
    async def set_state(req: StateTransitionRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        previous = rt.state_machine.state
        if req.state == JarvisState.MUTED:
            await rt.state_machine.hard_mute(reason=req.reason or "api_state_muted")
        elif req.state == JarvisState.ACTIVE and previous in (
            JarvisState.IDLE,
            JarvisState.MUTED,
        ):
            await rt.state_machine.wake(reason=req.reason or "api_state_active")
            await rt.voice.start()
            await rt.cameras.start()
            await rt.screen_buffer.start()
        else:
            await rt.state_machine.transition(req.state, reason=req.reason)
            if req.state == JarvisState.WATCHDOG and not rt.state_machine.is_muted:
                await rt.cameras.start()
        return rt.state_snapshot()

    @fastapi_app.post("/api/mute")
    async def hard_mute(req: ReasonRequest | None = Body(default=None)) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        reason = req.reason if req and req.reason else "api_hard_mute"
        await rt.state_machine.hard_mute(reason=reason)
        return rt.state_snapshot()

    @fastapi_app.post("/api/wake")
    async def wake(req: ReasonRequest | None = Body(default=None)) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        reason = req.reason if req and req.reason else "api_wake"
        await rt.state_machine.wake(reason=reason)
        await rt.voice.start()
        await rt.cameras.start()
        await rt.screen_buffer.start()
        briefing = await rt.triage.generate_wakeup_briefing()
        return {
            **rt.state_snapshot(),
            "briefing": briefing,
        }

    # ------------------------------------------------------------------
    # Chat & Perception
    # ------------------------------------------------------------------
    @fastapi_app.post("/api/chat")
    async def chat(req: ChatRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        if req.messages:
            msgs = [dict(m) for m in req.messages]
            query_text = next(
                (str(m.get("content", "")) for m in reversed(msgs) if m.get("role") == "user"),
                "",
            )
        elif req.message is not None:
            query_text = req.message
            msgs = [{"role": "user", "content": req.message}]
        else:
            raise HTTPException(status_code=400, detail="Provide 'message' or 'messages'.")

        memory_hits: list[dict[str, Any]] = []
        if req.include_memory and query_text.strip():
            memory_hits = await rt.memory.search_memory(
                query_text, user_id=req.user_id, limit=5
            )
            if memory_hits:
                mem_block = "\n".join(
                    f"- {m.get('text', '')}" for m in memory_hits if m.get("text")
                )
                if mem_block:
                    msgs.insert(
                        0,
                        {
                            "role": "system",
                            "content": f"Relevant episodic memory:\n{mem_block}",
                        },
                    )

        images: list[str] | None = None
        if req.include_screen and not rt.state_machine.is_muted:
            frames = rt.screen_buffer.get_latest_frames(n=2)
            extracted = [f["image_b64"] for f in frames if f.get("image_b64")]
            if extracted:
                images = extracted

        resp = await rt.swarm.chat(
            tier=req.tier,
            messages=msgs,
            temperature=req.temperature,
            max_tokens=req.max_tokens,
            images=images,
            json_mode=req.json_mode,
        )
        return {
            **resp.model_dump(),
            "reply": resp.content,
            "memory_used": len(memory_hits),
            "screen_frames_used": len(images or []),
        }

    @fastapi_app.post("/api/voice/turn")
    async def voice_turn(req: VoiceTurnRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        if req.wake:
            await rt.state_machine.wake(reason="voice_turn")

        if req.audio_b64:
            audio_bytes = _decode_b64_optional(req.audio_b64) or b""
            result = await rt.voice.process_audio_chunk(
                audio_bytes=audio_bytes,
                mime_type=req.mime_type,
                system_prompt=req.system_prompt,
            )
        elif req.text is not None:
            result = await rt.voice.process_text_turn(
                text=req.text,
                system_prompt=req.system_prompt,
            )
        else:
            raise HTTPException(status_code=400, detail="Provide 'text' or 'audio_b64'.")

        raw_audio = result.pop("audio_bytes", b"") or b""
        result["audio_b64"] = base64.b64encode(raw_audio).decode("ascii") if raw_audio else ""
        return result

    @fastapi_app.post("/api/voice/live")
    async def voice_live(req: VoiceTurnRequest) -> dict[str, Any]:
        """Run a bidirectional turn on Gemini 4 Live (models/gemini-4-live)."""
        rt = _rt(fastapi_app)
        if req.wake:
            await rt.state_machine.wake(reason="voice_live")
        if rt.state_machine.is_muted:
            return {"ok": False, "muted": True, "error": "JARVIS is in Hard Mute."}
        return await rt.swarm.gemini_live_turn(
            prompt=req.text,
            audio_b64=req.audio_b64,
            mime_type=req.mime_type,
            system_instruction=req.system_prompt,
        )

    @fastapi_app.get("/api/cameras/stream")
    async def cameras_stream() -> StreamingResponse:
        rt = _rt(fastapi_app)
        return StreamingResponse(
            rt.cameras.mjpeg_stream(),
            media_type="multipart/x-mixed-replace; boundary=frame",
        )

    @fastapi_app.post("/api/cameras/analyze")
    async def cameras_analyze(req: CameraAnalyzeRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        frame_bytes = _decode_b64_optional(req.image_b64)
        event = await rt.cameras.analyze_frame(
            camera_id=req.camera_id,
            frame_bytes=frame_bytes,
            detections=req.detections,
            motion_score=req.motion_score,
        )
        return {"anomaly": event}

    @fastapi_app.post("/api/lens/search")
    async def lens_search(req: LensSearchRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        image_bytes = _decode_b64_optional(req.image_b64)
        crop_box: tuple[int, int, int, int] | None = None
        if req.crop_box is not None:
            if len(req.crop_box) != 4:
                raise HTTPException(status_code=400, detail="crop_box must have 4 integers.")
            crop_box = (
                int(req.crop_box[0]),
                int(req.crop_box[1]),
                int(req.crop_box[2]),
                int(req.crop_box[3]),
            )
        try:
            return await rt.lens.search_image(
                image_bytes=image_bytes,
                image_url=req.image_url,
                query=req.query,
                crop_box=crop_box,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/screen/summarize")
    async def screen_summarize(req: ScreenSummarizeRequest | None = Body(default=None)) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        body = req or ScreenSummarizeRequest()
        return await rt.screen_buffer.summarize_context(
            swarm=rt.swarm,
            question=body.question,
            n_frames=body.n_frames,
        )

    @fastapi_app.post("/api/gestures/event")
    async def gestures_event(req: GestureEventRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).gestures.process_landmarks(
            gesture_name=req.gesture_name,
            monitor_index=req.monitor_index,
            delta=req.delta,
            gaze_target=req.gaze_target,
        )

    # ------------------------------------------------------------------
    # Browser & Open Loops / Triage
    # ------------------------------------------------------------------
    @fastapi_app.post("/api/browser/task")
    async def browser_task(req: BrowserTaskRequest) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).browser.run_task(
                goal=req.goal,
                start_url=req.start_url,
                max_steps=req.max_steps,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.get("/api/browser/tabs")
    async def browser_tabs() -> dict[str, Any]:
        tabs = await _rt(fastapi_app).browser.list_tabs()
        return {"tabs": tabs}

    @fastapi_app.get("/api/browser/status")
    async def browser_status() -> dict[str, Any]:
        return await _rt(fastapi_app).browser.get_status()

    @fastapi_app.post("/api/browser/launch")
    async def browser_launch(url: str | None = Body(default=None, embed=True)) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).browser.launch_chrome(start_url=url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/browser/open")
    async def browser_open(req: BrowserOpenRequest) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).browser.open_url(req.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/browser/extension/command")
    async def browser_extension_command(req: ExtensionCommandRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        try:
            return await rt.extension_bridge.send_command(
                rt.connection_manager,
                action=req.action,
                params=req.params,
                timeout=req.timeout,
            )
        except TimeoutError as exc:
            raise HTTPException(status_code=504, detail=str(exc)) from exc
        except RuntimeError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.get("/api/open-loops")
    async def list_open_loops(
        status: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = await _rt(fastapi_app).db.list_open_loops(status=status, limit=limit)
        return {"items": items}

    @fastapi_app.post("/api/open-loops")
    async def create_open_loop(req: OpenLoopCreateRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        item = await rt.db.add_open_loop(
            source=req.source,
            title=req.title,
            sender=req.sender,
            summary=req.summary,
            priority=req.priority,
            status=req.status,
            due_at=req.due_at,
            raw_payload=req.raw_payload,
        )
        await rt.event_bus.publish(
            JarvisEvent(
                type=EventType.OPEN_LOOP_CREATED,
                source="api",
                payload={"open_loop": item},
            )
        )
        return item

    @fastapi_app.patch("/api/open-loops/{loop_id}")
    async def update_open_loop(loop_id: int, req: OpenLoopUpdateRequest) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        updates = req.model_dump(exclude_none=True)
        updated = await rt.db.update_open_loop(loop_id, **updates)
        if updated is None:
            raise HTTPException(status_code=404, detail="Open loop not found.")
        await rt.event_bus.publish(
            JarvisEvent(
                type=EventType.OPEN_LOOP_UPDATED,
                source="api",
                payload={"open_loop": updated},
            )
        )
        return updated

    @fastapi_app.get("/api/briefing")
    async def get_briefing(limit: int = Query(default=10, ge=1, le=50)) -> dict[str, Any]:
        return await _rt(fastapi_app).triage.generate_wakeup_briefing(limit=limit)

    # ------------------------------------------------------------------
    # Analytics & Memory
    # ------------------------------------------------------------------
    @fastapi_app.get("/api/metrics")
    async def list_metrics(
        category: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        items = await _rt(fastapi_app).db.list_metrics(category=category, limit=limit)
        return {"items": items}

    @fastapi_app.post("/api/metrics")
    async def log_metric(req: MetricCreateRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).score_engine.log_score(
            category=req.category,
            name=req.name,
            value=req.value,
            unit=req.unit,
            notes=req.notes,
        )

    @fastapi_app.get("/api/metrics/trends")
    async def metrics_trends(
        category: str | None = Query(default=None),
        name: str | None = Query(default=None),
    ) -> dict[str, Any]:
        return await _rt(fastapi_app).score_engine.analyze_trends(
            category=category,
            name=name,
        )

    @fastapi_app.get("/api/memory")
    async def get_memory(
        q: str | None = Query(default=None),
        user_id: str = Query(default="default"),
        limit: int = Query(default=20, ge=1, le=200),
    ) -> dict[str, Any]:
        rt = _rt(fastapi_app)
        if q and q.strip():
            items = await rt.memory.search_memory(q, user_id=user_id, limit=limit)
        else:
            items = await rt.memory.list_memories(user_id=user_id, limit=limit)
        return {"items": items, "backend": rt.memory.backend_mode}

    @fastapi_app.post("/api/memory")
    async def add_memory(req: MemoryCreateRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).memory.add_memory(
            text=req.text,
            user_id=req.user_id,
            metadata=req.metadata,
        )

    # ------------------------------------------------------------------
    # Engineering Swarm
    # ------------------------------------------------------------------
    @fastapi_app.get("/api/swarm/jobs")
    async def list_swarm_jobs(
        status: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> dict[str, Any]:
        jobs = await _rt(fastapi_app).swarm_orchestrator.list_jobs(
            status=status, limit=limit
        )
        return {"jobs": jobs}

    @fastapi_app.post("/api/swarm/spawn")
    async def spawn_swarm_jobs(req: SwarmSpawnRequest) -> dict[str, Any]:
        jobs = await _rt(fastapi_app).swarm_orchestrator.spawn_agents(
            tasks=req.tasks,
            command_template=req.command_template,
        )
        return {"jobs": jobs}

    @fastapi_app.post("/api/swarm/jobs/{job_id}/stop")
    async def stop_swarm_job(job_id: int) -> dict[str, Any]:
        res = await _rt(fastapi_app).swarm_orchestrator.stop_job(job_id)
        if not res.get("ok"):
            raise HTTPException(status_code=404, detail=res.get("error", "Job not found."))
        return res

    @fastapi_app.delete("/api/swarm/jobs/{job_id}")
    async def delete_swarm_job(job_id: int) -> dict[str, Any]:
        res = await _rt(fastapi_app).swarm_orchestrator.cleanup_worktree(job_id)
        if not res.get("ok"):
            raise HTTPException(status_code=404, detail=res.get("error", "Job not found."))
        return res

    @fastapi_app.post("/api/swarm/visual-qa")
    async def swarm_visual_qa(req: VisualQARequest | None = Body(default=None)) -> dict[str, Any]:
        body = req or VisualQARequest()
        try:
            return await _rt(fastapi_app).visual_qa.audit_url(url=body.url)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/swarm/critic")
    async def swarm_critic(req: CriticRequest | None = Body(default=None)) -> dict[str, Any]:
        body = req or CriticRequest()
        return await _rt(fastapi_app).critic.audit_staged_diff(diff_text=body.diff_text)

    @fastapi_app.post("/api/swarm/crash-debug")
    async def swarm_crash_debug(req: CrashDebugRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).crash_debugger.analyze_crash(
            trace_text=req.trace_text,
            source_command=req.source_command,
        )

    # ------------------------------------------------------------------
    # Moonshots
    # ------------------------------------------------------------------
    @fastapi_app.get("/api/tools")
    async def list_tools() -> dict[str, Any]:
        tools = await _rt(fastapi_app).skill_forge.list_tools()
        return {"tools": tools}

    @fastapi_app.post("/api/tools/forge")
    async def forge_tool(req: ToolForgeRequest) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).skill_forge.forge_tool(
                name=req.name,
                description=req.description,
                target_url=req.target_url,
                code=req.code,
            )
        except (ValueError, SyntaxError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/tools/{name}/execute")
    async def execute_tool(
        name: str, req: ToolExecuteRequest | None = Body(default=None)
    ) -> dict[str, Any]:
        params = req.params if req else {}
        try:
            return await _rt(fastapi_app).skill_forge.execute_tool(name=name, params=params)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.get("/api/routines")
    async def list_routines() -> dict[str, Any]:
        routines = await _rt(fastapi_app).db.list_routines()
        return {"routines": routines}

    @fastapi_app.post("/api/routines")
    async def create_routine(req: RoutineCreateRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).anticipation.register_routine(
            title=req.title,
            cron_or_time=req.cron_or_time,
            action_type=req.action_type,
            payload=req.payload,
        )

    @fastapi_app.post("/api/routines/precompute")
    async def precompute_routines() -> dict[str, Any]:
        briefings = await _rt(fastapi_app).anticipation.precompute_upcoming()
        return {"briefings": briefings}

    @fastapi_app.post("/api/sprint/start")
    async def start_sprint(req: SprintStartRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).overnight_sprint.start_sprint(
            goal=req.goal,
            max_iterations=req.max_iterations,
            branch=req.branch,
        )

    @fastapi_app.post("/api/meeting/start")
    async def meeting_start(req: MeetingStartRequest | None = Body(default=None)) -> dict[str, Any]:
        body = req or MeetingStartRequest()
        return await _rt(fastapi_app).meeting_copilot.start_session(title=body.title)

    @fastapi_app.post("/api/meeting/chunk")
    async def meeting_chunk(req: MeetingChunkRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).meeting_copilot.ingest_transcript_chunk(
            speaker=req.speaker,
            text=req.text,
        )

    @fastapi_app.post("/api/meeting/stop")
    async def meeting_stop() -> dict[str, Any]:
        return await _rt(fastapi_app).meeting_copilot.stop_session()

    @fastapi_app.post("/api/phone/notify")
    async def phone_notify(req: PhoneNotifyRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).phone_hub.ingest_notification(
            app_name=req.app_name,
            title=req.title,
            body=req.body,
            sender=req.sender,
        )

    @fastapi_app.post("/api/phone/camera")
    async def phone_camera(req: PhoneCameraRequest) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).phone_hub.register_rtsp_camera(
                rtsp_url=req.rtsp_url,
                label=req.label,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/phone/command")
    async def phone_command(req: PhoneCommandRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).phone_hub.handle_remote_command(
            command=req.command,
            payload=req.payload,
        )

    @fastapi_app.post("/api/focus")
    async def set_focus(req: FocusModeRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).focus_guardian.set_focus_mode(
            active=req.active,
            reason=req.reason,
        )

    @fastapi_app.post("/api/focus/flush")
    async def flush_focus() -> dict[str, Any]:
        alerts = await _rt(fastapi_app).focus_guardian.flush_queued_alerts()
        return {"flushed": alerts, "count": len(alerts)}

    @fastapi_app.get("/api/pulse/rules")
    async def list_pulse_rules() -> dict[str, Any]:
        rules = await _rt(fastapi_app).db.list_pulse_rules()
        return {"rules": rules}

    @fastapi_app.post("/api/pulse/rules")
    async def create_pulse_rule(req: PulseRuleCreateRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).pulse_watcher.add_rule(
            name=req.name,
            kind=req.kind,
            target=req.target,
            condition=req.condition,
        )

    @fastapi_app.post("/api/pulse/evaluate")
    async def evaluate_pulse_rule(req: PulseEvaluateRequest) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).pulse_watcher.evaluate_rule(
                rule_id=req.rule_id,
                current_value=req.current_value,
            )
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

    @fastapi_app.post("/api/pulse/poll")
    async def poll_pulse_rules() -> dict[str, Any]:
        results = await _rt(fastapi_app).pulse_watcher.poll_all_rules()
        return {"results": results, "count": len(results)}

    @fastapi_app.get("/api/clipboard")
    async def list_clipboard(limit: int = Query(default=50, ge=1, le=200)) -> dict[str, Any]:
        items = await _rt(fastapi_app).db.list_clipboard_history(limit=limit)
        return {"items": items}

    @fastapi_app.post("/api/clipboard")
    async def capture_clipboard(req: ClipboardCaptureRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).clipboard_memory.capture_item(
            content=req.content,
            kind=req.kind,
            tags=req.tags,
        )

    @fastapi_app.get("/api/clipboard/search")
    async def search_clipboard(
        q: str = Query(default=""),
        limit: int = Query(default=10, ge=1, le=100),
    ) -> dict[str, Any]:
        items = await _rt(fastapi_app).clipboard_memory.search(query=q, limit=limit)
        return {"items": items}

    # ------------------------------------------------------------------
    # Connectors & OS Control
    # ------------------------------------------------------------------
    @fastapi_app.get("/api/connectors/status")
    async def connectors_status() -> dict[str, Any]:
        return await _rt(fastapi_app).connectors.status()

    @fastapi_app.get("/api/connectors/weather")
    async def connectors_weather(
        city: str = Query(default="Pilani"),
    ) -> dict[str, Any]:
        prod = _rt(fastapi_app).connectors.productivity
        if prod is None:
            raise HTTPException(status_code=503, detail="Productivity connector unavailable.")
        return await prod.get_weather(city=city)

    @fastapi_app.get("/api/connectors/search")
    async def connectors_search(
        q: str = Query(...),
        max_results: int = Query(default=5, ge=1, le=20),
    ) -> dict[str, Any]:
        search_conn = _rt(fastapi_app).connectors.search
        if search_conn is None:
            raise HTTPException(status_code=503, detail="Search connector unavailable.")
        return await search_conn.web_search(query=q, max_results=max_results)

    @fastapi_app.get("/api/connectors/news")
    async def connectors_news(
        source: str = Query(default="hn"),
        limit: int = Query(default=10, ge=1, le=50),
    ) -> dict[str, Any]:
        markets = _rt(fastapi_app).connectors.markets
        if markets is None:
            raise HTTPException(status_code=503, detail="Markets/news connector unavailable.")
        src = source.strip().lower()
        dispatch = {
            "hn": markets.get_hackernews_frontpage,
            "devto": markets.get_devto_articles,
            "spaceflight": markets.get_spaceflight_news,
        }
        fetcher = dispatch.get(src)
        if fetcher is None:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported news source '{source}'. Use 'hn', 'devto', or 'spaceflight'.",
            )
        items = await fetcher(limit=limit)
        return {"source": src, "items": items}

    @fastapi_app.get("/api/connectors/crypto")
    async def connectors_crypto(
        symbol: str = Query(default="BTCUSDT"),
    ) -> dict[str, Any]:
        markets = _rt(fastapi_app).connectors.markets
        if markets is None:
            raise HTTPException(status_code=503, detail="Markets connector unavailable.")
        return await markets.get_crypto_price(symbol)

    @fastapi_app.get("/api/connectors/stock")
    async def connectors_stock(
        symbol: str = Query(default="AAPL"),
    ) -> dict[str, Any]:
        markets = _rt(fastapi_app).connectors.markets
        if markets is None:
            raise HTTPException(status_code=503, detail="Markets connector unavailable.")
        return await markets.get_stock_quote(symbol)

    @fastapi_app.get("/api/connectors/forex")
    async def connectors_forex(
        base: str = Query(default="USD"),
        symbols: str = Query(default="EUR,INR"),
    ) -> dict[str, Any]:
        markets = _rt(fastapi_app).connectors.markets
        if markets is None:
            raise HTTPException(status_code=503, detail="Markets connector unavailable.")
        symbol_list = [s.strip() for s in symbols.split(",") if s.strip()]
        return await markets.get_forex_rates(base=base, symbols=symbol_list or None)

    @fastapi_app.post("/api/connectors/ntfy")
    async def connectors_ntfy(req: NtfyRequest) -> dict[str, Any]:
        try:
            return await _rt(fastapi_app).connectors.phone_push.send_ntfy(
                topic=req.topic,
                message=req.message,
                title=req.title,
                priority=req.priority,
                actions=req.actions,
                base_url=req.base_url,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @fastapi_app.post("/api/os/command")
    async def os_command(req: OSCommandRequest) -> dict[str, Any]:
        result = await _rt(fastapi_app).os_control.route_and_execute(req.text)
        return result.model_dump()

    @fastapi_app.post("/api/os/operate")
    async def os_operate(req: OSOperateRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).os_control.operate_screen(
            req.instruction, max_steps=req.max_steps
        )

    @fastapi_app.post("/api/os/window")
    async def os_window(req: OSWindowRequest) -> dict[str, Any]:
        return await _rt(fastapi_app).os_control.window_action(
            action=req.action,
            target=req.target,
            hwnd=req.hwnd,
        )

    @fastapi_app.get("/api/os/apps")
    async def os_apps(refresh: bool = Query(default=False)) -> dict[str, Any]:
        apps = await _rt(fastapi_app).os_control.list_apps(refresh=refresh)
        return {"apps": apps}

    @fastapi_app.get("/api/os/windows")
    async def os_windows() -> dict[str, Any]:
        windows = await _rt(fastapi_app).os_control.list_windows()
        return {"windows": windows}

    @fastapi_app.get("/api/os/status")
    async def os_status() -> dict[str, Any]:
        return await _rt(fastapi_app).os_control.system_status()

    # ------------------------------------------------------------------
    # WebSocket Endpoints
    # ------------------------------------------------------------------
    async def _authorize_ws(websocket: WebSocket) -> bool:
        expected = resolved_settings.api_token.strip()
        if not expected:
            return True
        provided = websocket.query_params.get("token", "").strip()
        if not provided:
            provided = websocket.headers.get("X-Jarvis-Token", "").strip()
        if not hmac.compare_digest(provided, expected):
            await websocket.close(code=1008, reason="Unauthorized")
            return False
        return True

    @fastapi_app.websocket("/ws/hud")
    async def ws_hud(websocket: WebSocket) -> None:
        if not await _authorize_ws(websocket):
            return
        rt = _rt(fastapi_app)
        await rt.connection_manager.connect("hud", websocket)
        try:
            await websocket.send_json(
                {
                    "type": "state_snapshot",
                    **rt.state_snapshot(),
                }
            )
            while True:
                data = await websocket.receive_json()
                if not isinstance(data, dict):
                    continue
                msg_type = str(data.get("type") or data.get("command") or "").lower()
                if msg_type == "ping":
                    await websocket.send_json({"type": "pong", **rt.state_snapshot()})
                elif msg_type == "mute":
                    await rt.state_machine.hard_mute(reason="ws_hud_mute")
                elif msg_type == "wake":
                    await rt.state_machine.wake(reason="ws_hud_wake")
                elif msg_type == "state":
                    await websocket.send_json(
                        {"type": "state_snapshot", **rt.state_snapshot()}
                    )
        except (WebSocketDisconnect, RuntimeError, ValueError, json.JSONDecodeError):
            pass
        finally:
            rt.connection_manager.disconnect("hud", websocket)

    @fastapi_app.websocket("/ws/extension")
    async def ws_extension(websocket: WebSocket) -> None:
        if not await _authorize_ws(websocket):
            return
        rt = _rt(fastapi_app)
        await rt.connection_manager.connect("extension", websocket)
        try:
            while True:
                payload = await websocket.receive_json()
                if isinstance(payload, dict):
                    if rt.extension_bridge.resolve_command(payload):
                        continue
                    if payload.get("type") == "ping":
                        await websocket.send_json({"type": "pong", "ts": payload.get("ts")})
                        continue
                    created = await rt.triage.ingest_extension_messages(payload)
                    await websocket.send_json(
                        {
                            "ok": True,
                            "created_count": len(created),
                            "open_loops": created,
                        }
                    )
        except (WebSocketDisconnect, RuntimeError, ValueError, json.JSONDecodeError):
            pass
        finally:
            rt.connection_manager.disconnect("extension", websocket)

    @fastapi_app.websocket("/ws/phone")
    async def ws_phone(websocket: WebSocket) -> None:
        if not await _authorize_ws(websocket):
            return
        rt = _rt(fastapi_app)
        await rt.connection_manager.connect("phone", websocket)
        try:
            while True:
                payload = await websocket.receive_json()
                if not isinstance(payload, dict):
                    continue
                kind = str(payload.get("type") or "").lower()
                if kind == "notification" or (
                    "app_name" in payload and ("body" in payload or "title" in payload)
                ):
                    res = await rt.phone_hub.ingest_notification(
                        app_name=str(payload.get("app_name", "phone")),
                        title=str(payload.get("title", "")),
                        body=str(payload.get("body", "")),
                        sender=str(payload.get("sender", "")),
                    )
                elif "rtsp_url" in payload:
                    res = await rt.phone_hub.register_rtsp_camera(
                        rtsp_url=str(payload["rtsp_url"]),
                        label=str(payload.get("label", "CAM 2")),
                    )
                else:
                    res = await rt.phone_hub.handle_remote_command(
                        command=str(payload.get("command") or kind or "ping"),
                        payload=payload.get("payload")
                        if isinstance(payload.get("payload"), dict)
                        else payload,
                    )
                await websocket.send_json(res)
        except (WebSocketDisconnect, RuntimeError, ValueError, json.JSONDecodeError):
            pass
        finally:
            rt.connection_manager.disconnect("phone", websocket)

    return fastapi_app


app = create_app()
