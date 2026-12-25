"""OpenRouter free-tier multi-model swarm client with automatic fallback."""

from __future__ import annotations

import base64
import hashlib
import json
import logging
import math
from typing import Any

import httpx
from pydantic import BaseModel, Field

from .config import SWARM_MODELS, get_settings

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class SwarmResponse(BaseModel):
    """Structured response returned by OpenRouterSwarm.chat."""

    content: str
    model: str
    tier: str
    fallback: bool = False
    usage: dict[str, Any] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


def _hash_embedding(text: str, dims: int = 64) -> list[float]:
    """Deterministic unit-normalized hash embedding for offline fallback."""
    vec = [0.0] * dims
    tokens = text.lower().split() or [text.lower()]
    for tok in tokens:
        digest = hashlib.sha256(tok.encode("utf-8")).digest()
        for i in range(dims):
            byte_val = digest[i % len(digest)]
            vec[i] += (byte_val / 127.5) - 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _normalize_image_url(image: str) -> str:
    if image.startswith(("http://", "https://", "data:")):
        return image
    return f"data:image/jpeg;base64,{image}"


def _prepare_messages(
    messages: list[dict[str, Any]], images: list[str] | None
) -> list[dict[str, Any]]:
    copied = [dict(m) for m in messages]
    if not images or not copied:
        return copied

    last = copied[-1]
    content = last.get("content", "")
    if isinstance(content, list):
        parts = list(content)
    else:
        parts = [{"type": "text", "text": str(content)}]
    for img in images:
        parts.append(
            {
                "type": "image_url",
                "image_url": {"url": _normalize_image_url(img)},
            }
        )
    last["content"] = parts
    return copied


class OpenRouterSwarm:
    """Async OpenRouter client routing across tiered free-model fallback chains."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        timeout: float = 45.0,
        client: httpx.AsyncClient | None = None,
        gemini_api_key: str | None = None,
    ) -> None:
        settings = get_settings()
        self.api_key = (
            api_key if api_key is not None else settings.openrouter_api_key
        )
        self.gemini_api_key = (
            gemini_api_key if gemini_api_key is not None else settings.gemini_api_key
        )
        self.base_url = (
            base_url if base_url is not None else settings.openrouter_base_url
        ).rstrip("/")
        self.timeout = timeout
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "OpenRouterSwarm":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying httpx.AsyncClient if owned by this instance."""
        if self._owns_client:
            await self._client.aclose()

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
            "HTTP-Referer": "http://localhost:8765",
            "X-Title": "PROJECT J.A.R.V.I.S.",
        }

    def _local_chat_fallback(
        self,
        tier: str,
        messages: list[dict[str, Any]],
        json_mode: bool = False,
        reason: str = "offline_synthesis",
    ) -> SwarmResponse:
        last_text = ""
        for msg in reversed(messages):
            if msg.get("role") == "user":
                content = msg.get("content", "")
                if isinstance(content, list):
                    last_text = " ".join(
                        str(p.get("text", ""))
                        for p in content
                        if isinstance(p, dict) and p.get("type") == "text"
                    ).strip()
                else:
                    last_text = str(content)
                break

        if json_mode:
            payload = {
                "status": "local_fallback",
                "tier": tier,
                "reason": reason,
                "summary": f"Local synthesis for: {last_text[:180]}",
            }
            content_out = json.dumps(payload)
        else:
            snippet = last_text[:180].strip() if last_text else ""
            if snippet:
                content_out = (
                    f"My cloud models are momentarily unreachable, so I'm running locally. "
                    f"I caught your request regarding \"{snippet}\" — give me a moment and try again shortly."
                )
            else:
                content_out = "I'm online in local mode right now. Cloud models are momentarily unreachable, so feel free to try again in a moment."

        return SwarmResponse(
            content=content_out,
            model=f"local/{tier}-fallback",
            tier=tier,
            fallback=True,
        )

    def _models_for_tier(self, tier: str) -> list[str]:
        swarm_models = get_settings().swarm_models
        return swarm_models.get(tier) or SWARM_MODELS.get(tier) or swarm_models.get("triage") or SWARM_MODELS["triage"]

    def _gemini_models_for_tier(self, tier: str) -> list[str]:
        settings = get_settings()
        primary_gemma = settings.gemini_gemma_model or "gemma-4-26b-a4b-it"
        if tier in {"voice_fast", "triage"}:
            return ["gemini-2.5-flash", "gemini-flash-latest", primary_gemma, "gemma-4-31b-it"]
        return [primary_gemma, "gemini-2.5-flash", "gemini-flash-latest", "gemma-4-31b-it"]

    async def _chat_gemini(
        self,
        tier: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.3,
        max_tokens: int = 1024,
        images: list[str] | None = None,
        json_mode: bool = False,
    ) -> SwarmResponse | None:
        if not self.gemini_api_key:
            return None

        system_parts: list[dict[str, str]] = []
        contents: list[dict[str, Any]] = []
        for msg in messages:
            role = str(msg.get("role", "user")).lower()
            raw_content = msg.get("content", "")
            text = (
                " ".join(str(p.get("text", "")) for p in raw_content if isinstance(p, dict))
                if isinstance(raw_content, list)
                else str(raw_content)
            )
            if role == "system":
                if text.strip():
                    system_parts.append({"text": text})
                continue
            gemini_role = "model" if role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": text}]})

        if not contents:
            contents = [{"role": "user", "parts": [{"text": "Hello"}]}]

        if images:
            for img in images:
                b64 = img.split(",", 1)[-1] if img.startswith("data:") else img
                if not b64.startswith(("http://", "https://")):
                    contents[-1]["parts"].append(
                        {"inlineData": {"mimeType": "image/jpeg", "data": b64}}
                    )

        gen_config: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        }
        if json_mode:
            gen_config["responseMimeType"] = "application/json"

        if not system_parts:
            system_parts.append(
                {
                    "text": (
                        "You are J.A.R.V.I.S., a calm, sharp, witty, human-sounding personal AI "
                        "operating system. Reply naturally in 1 to 3 crisp sentences with zero "
                        "markdown clutter or robotic disclaimers."
                    )
                }
            )

        payload: dict[str, Any] = {
            "contents": contents,
            "generationConfig": gen_config,
            "systemInstruction": {"parts": system_parts},
        }

        for model in self._gemini_models_for_tier(tier):
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            try:
                resp = await self._client.post(
                    url, params={"key": self.gemini_api_key}, json=payload, timeout=8.0
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                logger.warning("Gemini transport error on %s: %s", model, exc)
                continue

            if resp.status_code in _RETRYABLE_STATUS_CODES or resp.status_code >= 400:
                logger.warning("Gemini HTTP %s on %s", resp.status_code, model)
                continue

            try:
                data = resp.json()
            except (ValueError, json.JSONDecodeError):
                continue

            candidates = data.get("candidates") or []
            if not candidates:
                continue
            parts = (candidates[0].get("content") or {}).get("parts") or []
            # Exclude reasoning/thought parts (e.g. Gemma 4 thinking tokens) so TTS/HUD stays clean
            answer_parts = [
                str(p.get("text", ""))
                for p in parts
                if isinstance(p, dict) and not p.get("thought") and p.get("text")
            ]
            if not answer_parts:
                answer_parts = [
                    str(p.get("text", ""))
                    for p in parts
                    if isinstance(p, dict) and p.get("text")
                ]
            text_out = "".join(answer_parts).strip()
            if not text_out:
                continue

            return SwarmResponse(
                content=text_out,
                model=model,
                tier=tier,
                fallback=False,
                usage=data.get("usageMetadata") or {},
                raw=data,
            )
        return None

    async def gemini_live_turn(
        self,
        prompt: str | None = None,
        audio_b64: str | None = None,
        mime_type: str = "audio/pcm;rate=16000",
        system_instruction: str | None = None,
        model: str | None = None,
    ) -> dict[str, Any]:
        """Run a bidirectional turn against Gemini 4 Live (BidiGenerateContent WebSocket)."""
        if not self.gemini_api_key:
            return {
                "ok": False,
                "error": "GEMINI_API_KEY is not configured.",
                "model": model or get_settings().gemini_live_model,
            }

        try:
            import asyncio
            import websockets  # type: ignore[import-not-found]
        except ImportError:
            return {"ok": False, "error": "websockets package not installed."}

        target_model = model or get_settings().gemini_live_model or "models/gemini-4-live"
        if not target_model.startswith("models/"):
            target_model = f"models/{target_model}"

        ws_url = (
            "wss://generativelanguage.googleapis.com/ws/"
            "google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent"
            f"?key={self.gemini_api_key}"
        )

        setup_cfg: dict[str, Any] = {
            "model": target_model,
            "generationConfig": {"responseModalities": ["AUDIO"]},
            "outputAudioTranscription": {},
        }
        if system_instruction:
            setup_cfg["systemInstruction"] = {"parts": [{"text": system_instruction}]}

        parts: list[dict[str, Any]] = []
        if prompt:
            parts.append({"text": prompt})
        if audio_b64:
            parts.append({"inlineData": {"mimeType": mime_type, "data": audio_b64}})
        if not parts:
            parts.append({"text": "Hello JARVIS."})

        audio_chunks: list[bytes] = []
        transcript_parts: list[str] = []

        async with websockets.connect(ws_url, open_timeout=15) as ws:
            await ws.send(json.dumps({"setup": setup_cfg}))
            await asyncio.wait_for(ws.recv(), timeout=10)
            await ws.send(
                json.dumps(
                    {
                        "clientContent": {
                            "turns": [{"role": "user", "parts": parts}],
                            "turnComplete": True,
                        }
                    }
                )
            )
            for _ in range(80):
                raw_msg = await asyncio.wait_for(ws.recv(), timeout=15)
                msg = json.loads(raw_msg)
                sc = msg.get("serverContent") or {}
                for p in (sc.get("modelTurn") or {}).get("parts") or []:
                    inline = p.get("inlineData") or {}
                    if inline.get("data"):
                        audio_chunks.append(base64.b64decode(inline["data"]))
                out_tx = (sc.get("outputTranscription") or {}).get("text")
                if out_tx:
                    transcript_parts.append(out_tx)
                if sc.get("turnComplete"):
                    break

        combined_audio = b"".join(audio_chunks)
        return {
            "ok": True,
            "model": target_model,
            "transcript": "".join(transcript_parts).strip(),
            "audio_b64": base64.b64encode(combined_audio).decode("ascii") if combined_audio else "",
            "audio_mime": "audio/pcm;rate=24000",
            "audio_bytes": len(combined_audio),
        }

    async def chat(
        self,
        tier: str,
        messages: list[dict[str, Any]],
        temperature: float = 0.3,
        max_tokens: int = 1024,
        images: list[str] | None = None,
        json_mode: bool = False,
    ) -> SwarmResponse:
        """Send a chat completion request, failing over across configured swarm models."""
        models = self._models_for_tier(tier)
        if not self.api_key:
            gemini_resp = await self._chat_gemini(
                tier=tier,
                messages=messages,
                temperature=temperature,
                max_tokens=max_tokens,
                images=images,
                json_mode=json_mode,
            )
            if gemini_resp is not None:
                return gemini_resp
            return self._local_chat_fallback(
                tier=tier,
                messages=messages,
                json_mode=json_mode,
                reason="missing_api_key",
            )

        prepared_messages = _prepare_messages(messages, images)
        last_error = "all_models_failed"

        for model in models:
            body: dict[str, Any] = {
                "model": model,
                "messages": prepared_messages,
                "temperature": temperature,
                "max_tokens": max_tokens,
            }
            if json_mode:
                body["response_format"] = {"type": "json_object"}

            try:
                resp = await self._client.post(
                    f"{self.base_url}/chat/completions",
                    headers=self._headers(),
                    json=body,
                )
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_error = f"{model}: {exc}"
                logger.warning("Swarm transport error on %s: %s", model, exc)
                continue

            if resp.status_code in _RETRYABLE_STATUS_CODES:
                last_error = f"{model}: HTTP {resp.status_code}"
                logger.warning(
                    "Swarm retryable status %s on %s; trying next fallback.",
                    resp.status_code,
                    model,
                )
                continue

            if resp.status_code >= 400:
                last_error = f"{model}: HTTP {resp.status_code} {resp.text[:200]}"
                logger.warning("Swarm HTTP error on %s: %s", model, resp.status_code)
                continue

            try:
                data = resp.json()
            except (ValueError, json.JSONDecodeError) as exc:
                last_error = f"{model}: invalid JSON ({exc})"
                logger.warning("Swarm invalid JSON on %s: %s", model, exc)
                continue
            choices = data.get("choices") or []
            if not choices:
                last_error = f"{model}: empty choices"
                continue
            message = choices[0].get("message") or {}
            content = message.get("content", "")
            return SwarmResponse(
                content=str(content),
                model=data.get("model", model),
                tier=tier,
                fallback=False,
                usage=data.get("usage") or {},
                raw=data,
            )

        return self._local_chat_fallback(
            tier=tier,
            messages=messages,
            json_mode=json_mode,
            reason=last_error,
        )

    async def embed(self, texts: list[str]) -> list[list[float]]:
        """Generate embeddings via nvidia/nemotron-3.5-embed-8b with offline fallback."""
        if not texts:
            return []
        if not self.api_key:
            return [_hash_embedding(t) for t in texts]

        model = self._models_for_tier("embed")[0]
        try:
            resp = await self._client.post(
                f"{self.base_url}/embeddings",
                headers=self._headers(),
                json={"model": model, "input": texts},
            )
            if resp.status_code < 400:
                try:
                    data = resp.json()
                except (ValueError, json.JSONDecodeError) as exc:
                    logger.warning("Embedding response invalid JSON: %s", exc)
                    data = {}
                items = sorted(data.get("data", []), key=lambda x: x.get("index", 0))
                vectors = [item["embedding"] for item in items if "embedding" in item]
                if len(vectors) == len(texts):
                    return vectors
        except Exception as exc:
            logger.warning("Embedding call failed, using deterministic fallback: %s", exc)

        return [_hash_embedding(t) for t in texts]

    async def transcribe_audio(
        self, audio_bytes: bytes, mime_type: str = "audio/wav"
    ) -> dict[str, Any]:
        """Transcribe audio via inworld/realtime-stt-1.5 (with offline fallback)."""
        model = self._models_for_tier("stt")[0]
        if not audio_bytes:
            return {"text": "", "model": model, "fallback": True}
        if not self.api_key:
            return {
                "text": "",
                "model": f"local/{model}-offline",
                "fallback": True,
                "reason": "missing_api_key",
            }

        audio_b64 = base64.b64encode(audio_bytes).decode("ascii")
        try:
            resp = await self._client.post(
                f"{self.base_url}/audio/transcriptions",
                headers=self._headers(),
                json={
                    "model": model,
                    "audio": audio_b64,
                    "mime_type": mime_type,
                },
            )
            if resp.status_code < 400:
                try:
                    data = resp.json()
                except (ValueError, json.JSONDecodeError) as exc:
                    logger.warning("STT response invalid JSON: %s", exc)
                    data = {}
                if isinstance(data, dict) and data:
                    return {
                        "text": data.get("text", ""),
                        "model": data.get("model", model),
                        "fallback": False,
                        "raw": data,
                    }
        except Exception as exc:
            logger.warning("STT call failed: %s", exc)

        return {
            "text": "",
            "model": f"local/{model}-fallback",
            "fallback": True,
            "reason": "stt_unavailable",
        }

    async def synthesize_speech(
        self, text: str, voice: str = "jarvis"
    ) -> dict[str, Any]:
        """Synthesize speech via inworld-ai/realtime-tts-2-flash (with offline fallback)."""
        model = self._models_for_tier("tts")[0]
        if not text.strip():
            return {"audio_bytes": b"", "mime_type": "audio/mpeg", "model": model, "fallback": True}
        if not self.api_key:
            return {
                "audio_bytes": b"",
                "mime_type": "audio/mpeg",
                "model": f"local/{model}-offline",
                "fallback": True,
                "text": text,
                "reason": "missing_api_key",
            }

        try:
            resp = await self._client.post(
                f"{self.base_url}/audio/speech",
                headers=self._headers(),
                json={
                    "model": model,
                    "input": text,
                    "voice": voice,
                },
            )
            if resp.status_code < 400:
                return {
                    "audio_bytes": resp.content,
                    "mime_type": resp.headers.get("content-type", "audio/mpeg"),
                    "model": model,
                    "fallback": False,
                }
        except Exception as exc:
            logger.warning("TTS call failed: %s", exc)

        return {
            "audio_bytes": b"",
            "mime_type": "audio/mpeg",
            "model": f"local/{model}-fallback",
            "fallback": True,
            "text": text,
            "reason": "tts_unavailable",
        }
