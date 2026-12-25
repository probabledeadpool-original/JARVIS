"""Feature 1 — Offline Wake Word + Full-Duplex Interruptible Voice Loop."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm
from ..state_machine import JarvisState, StateMachine

logger = logging.getLogger(__name__)


def _enqueue_audio(q: asyncio.Queue[bytes], item: bytes) -> None:
    """Safely enqueue an audio chunk from the event loop, dropping if full."""
    try:
        q.put_nowait(item)
    except asyncio.QueueFull:
        pass


class VoiceLoopManager:
    """Manages offline wake-word detection and full-duplex interruptible voice turns."""

    def __init__(
        self,
        state_machine: StateMachine,
        event_bus: EventBus,
        swarm: OpenRouterSwarm,
        wake_keyword: str = "jarvis",
        sample_rate: int = 16000,
        chunk_samples: int = 1280,
    ) -> None:
        self.state_machine = state_machine
        self.event_bus = event_bus
        self.swarm = swarm
        self.wake_keyword = wake_keyword
        self.sample_rate = sample_rate
        self.chunk_samples = chunk_samples

        self._running = False
        self._is_speaking = False
        self._interrupted = False
        self._mic_stream: Any = None
        self._loop_task: asyncio.Task[None] | None = None
        self._playback_task: asyncio.Task[Any] | None = None
        self._oww_model: Any = None

        # Hard Mute must immediately halt mic capture and audio playback.
        self.state_machine.register_mute_hook(self.stop)

    @property
    def is_running(self) -> bool:
        """Whether the voice loop is currently active."""
        return self._running

    @property
    def is_speaking(self) -> bool:
        """Whether TTS audio playback is currently in progress."""
        return self._is_speaking

    async def start(self) -> bool:
        """Start wake-word / mic capture if not muted.

        Uses openwakeword + sounddevice when installed; falls back cleanly to
        software/API ingestion mode when hardware or optional packages are absent.
        """
        if self.state_machine.is_muted:
            logger.info("VoiceLoopManager.start() skipped: system is MUTED.")
            return False
        if self._running:
            return True

        self._running = True
        self._interrupted = False

        try:
            import numpy as np  # type: ignore[import-not-found]
            import sounddevice as sd  # type: ignore[import-not-found]
            from openwakeword.model import Model as OWWModel  # type: ignore[import-not-found]
        except ImportError:
            logger.info(
                "openwakeword/sounddevice/numpy unavailable; "
                "VoiceLoopManager running in API/software ingestion mode."
            )
            return True

        try:
            self._oww_model = await asyncio.to_thread(OWWModel)
            loop = asyncio.get_running_loop()
            audio_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=32)

            def _audio_callback(indata: Any, frames: int, time_info: Any, status: Any) -> None:
                if not self._running or self.state_machine.is_muted:
                    return
                pcm = (indata[:, 0] * 32767).astype(np.int16).tobytes()
                try:
                    loop.call_soon_threadsafe(_enqueue_audio, audio_queue, pcm)
                except RuntimeError:
                    pass

            def _open_and_start_stream() -> Any:
                stream = sd.InputStream(
                    samplerate=self.sample_rate,
                    channels=1,
                    dtype="float32",
                    blocksize=self.chunk_samples,
                    callback=_audio_callback,
                )
                stream.start()
                return stream

            self._mic_stream = await asyncio.to_thread(_open_and_start_stream)
            self._loop_task = asyncio.create_task(
                self._wake_word_loop(audio_queue, np),
                name="jarvis-wake-word-loop",
            )
        except Exception as exc:
            logger.warning(
                "Audio hardware init failed (%s); continuing in API ingestion mode.",
                exc,
            )
            await asyncio.to_thread(self._close_mic_stream)

        return True

    def _close_mic_stream(self) -> None:
        stream = self._mic_stream
        self._mic_stream = None
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception as exc:  # pragma: no cover - defensive hardware cleanup
                logger.debug("Error closing mic stream: %s", exc)

    async def _wake_word_loop(
        self, audio_queue: asyncio.Queue[bytes], np_mod: Any
    ) -> None:
        """Continuously score incoming PCM frames for the wake word."""
        try:
            while self._running and not self.state_machine.is_muted:
                pcm_bytes = await audio_queue.get()
                if self._oww_model is None:
                    continue
                samples = np_mod.frombuffer(pcm_bytes, dtype=np_mod.int16)
                predictions = await asyncio.to_thread(self._oww_model.predict, samples)
                for model_name, score in predictions.items():
                    if float(score) >= 0.5:
                        await self.process_wake_word(
                            keyword=str(model_name), score=float(score)
                        )
                        break
        except asyncio.CancelledError:
            return

    async def stop(self) -> None:
        """Immediately stop mic capture and interrupt any active speech playback."""
        self._running = False
        await asyncio.to_thread(self._close_mic_stream)

        task = self._loop_task
        self._loop_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        await self.interrupt_speech()

    async def interrupt_speech(self) -> None:
        """Interrupt active TTS playback immediately (barge-in or Hard Mute)."""
        self._interrupted = True
        self._is_speaking = False

        task = self._playback_task
        self._playback_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

        try:
            import sounddevice as sd  # type: ignore[import-not-found]

            await asyncio.to_thread(sd.stop)
        except ImportError:
            pass
        except Exception as exc:  # pragma: no cover
            logger.debug("sounddevice.stop() error: %s", exc)

    async def process_wake_word(
        self, keyword: str = "jarvis", score: float = 1.0
    ) -> JarvisState:
        """Handle a detected wake word, interrupting speech and waking J.A.R.V.I.S."""
        if self._is_speaking:
            await self.interrupt_speech()
        return await self.state_machine.wake(
            reason=f"wake_word:{keyword} (score={score:.2f})"
        )

    async def _play_audio_bytes(self, audio_bytes: bytes) -> None:
        """Play synthesized audio bytes via sounddevice if available."""
        if not audio_bytes or self._interrupted or self.state_machine.is_muted:
            return
        try:
            import io
            import wave
            import numpy as np  # type: ignore[import-not-found]
            import sounddevice as sd  # type: ignore[import-not-found]
        except ImportError:
            return

        def _play_sync() -> None:
            try:
                with wave.open(io.BytesIO(audio_bytes), "rb") as wf:
                    rate = wf.getframerate()
                    frames = wf.readframes(wf.getnframes())
                    pcm = np.frombuffer(frames, dtype=np.int16)
                    sd.play(pcm, samplerate=rate)
                    sd.wait()
            except Exception:
                # Non-WAV formats (e.g. MP3) are streamed to HUD/clients over WebSocket.
                return

        self._is_speaking = True
        try:
            await asyncio.to_thread(_play_sync)
        finally:
            self._is_speaking = False

    async def process_text_turn(
        self, text: str, system_prompt: str | None = None
    ) -> dict[str, Any]:
        """Run voice_fast LLM + TTS synthesis for an already-transcribed utterance."""
        if self.state_machine.is_muted:
            return {
                "muted": True,
                "transcript": text,
                "response": "",
                "audio_bytes": b"",
                "interrupted": False,
            }

        if self._is_speaking:
            await self.interrupt_speech()

        self._interrupted = False
        messages: list[dict[str, Any]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": text})

        llm_resp = await self.swarm.chat(tier="voice_fast", messages=messages)
        if self._interrupted or self.state_machine.is_muted:
            return {
                "muted": self.state_machine.is_muted,
                "transcript": text,
                "response": llm_resp.content,
                "model": llm_resp.model,
                "audio_bytes": b"",
                "interrupted": True,
            }

        tts_resp = await self.swarm.synthesize_speech(llm_resp.content)
        if self._interrupted or self.state_machine.is_muted:
            return {
                "muted": self.state_machine.is_muted,
                "transcript": text,
                "response": llm_resp.content,
                "model": llm_resp.model,
                "audio_bytes": b"",
                "interrupted": True,
            }
        audio_out: bytes = tts_resp.get("audio_bytes", b"") or b""

        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.VOICE_RESPONSE,
                source="voice",
                payload={
                    "text": llm_resp.content,
                    "model": llm_resp.model,
                    "tier": llm_resp.tier,
                    "fallback": llm_resp.fallback,
                    "has_audio": bool(audio_out),
                    "mime_type": tts_resp.get("mime_type", "audio/mpeg"),
                },
            )
        )

        if audio_out and not self._interrupted and not self.state_machine.is_muted:
            self._playback_task = asyncio.create_task(
                self._play_audio_bytes(audio_out),
                name="jarvis-tts-playback",
            )
            try:
                await self._playback_task
            except asyncio.CancelledError:
                pass
            finally:
                self._playback_task = None

        return {
            "muted": False,
            "transcript": text,
            "response": llm_resp.content,
            "model": llm_resp.model,
            "fallback": llm_resp.fallback,
            "audio_bytes": audio_out,
            "mime_type": tts_resp.get("mime_type", "audio/mpeg"),
            "interrupted": self._interrupted,
        }

    async def process_audio_chunk(
        self,
        audio_bytes: bytes,
        mime_type: str = "audio/wav",
        system_prompt: str | None = None,
    ) -> dict[str, Any]:
        """Full-duplex turn: barge-in -> STT -> VOICE_TRANSCRIPT -> voice_fast -> TTS -> VOICE_RESPONSE."""
        if self.state_machine.is_muted:
            return {
                "muted": True,
                "transcript": "",
                "response": "",
                "audio_bytes": b"",
                "interrupted": False,
            }

        if self._is_speaking:
            await self.interrupt_speech()

        stt_result = await self.swarm.transcribe_audio(
            audio_bytes, mime_type=mime_type
        )
        if self.state_machine.is_muted:
            return {
                "muted": True,
                "transcript": "",
                "response": "",
                "audio_bytes": b"",
                "interrupted": False,
            }
        transcript = str(stt_result.get("text") or "").strip()

        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.VOICE_TRANSCRIPT,
                source="voice",
                payload={
                    "text": transcript,
                    "model": stt_result.get("model", ""),
                    "fallback": bool(stt_result.get("fallback", False)),
                },
            )
        )

        if not transcript:
            return {
                "muted": self.state_machine.is_muted,
                "transcript": "",
                "response": "",
                "audio_bytes": b"",
                "interrupted": False,
            }

        return await self.process_text_turn(transcript, system_prompt=system_prompt)
