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
    ) -> None:
        settings = get_settings()
        self.api_key = (
            api_key if api_key is not None else settings.openrouter_api_key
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
            snippet = last_text[:200] if last_text else "ready"
            content_out = (
                f"[JARVIS Local Synthesis | tier={tier} | {reason}] "
                f"Processed request: {snippet}"
            )

        return SwarmResponse(
            content=content_out,
            model=f"local/{tier}-fallback",
            tier=tier,
            fallback=True,
        )

    def _models_for_tier(self, tier: str) -> list[str]:
        swarm_models = get_settings().swarm_models
        return swarm_models.get(tier) or SWARM_MODELS.get(tier) or swarm_models.get("triage") or SWARM_MODELS["triage"]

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
