"""Configuration and OpenRouter Swarm model registry for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from pydantic import BaseModel, Field

try:
    from dotenv import dotenv_values
except ImportError:  # pragma: no cover - optional fallback
    dotenv_values = None  # type: ignore[assignment]


BACKEND_DIR = Path(__file__).resolve().parent.parent
REPO_ROOT = BACKEND_DIR.parent

SWARM_MODELS: dict[str, list[str]] = {
    "master": [
        "z-ai/glm-5.3:free",
        "nvidia/nemotron-3-ultra-550b-a5b:free",
    ],
    "vision": [
        "nvidia/nemotron-3.5-super-vl:free",
        "nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free",
    ],
    "voice_fast": [
        "google/gemma-4-26b-a4b-it:free",
        "google/gemma-4-31b-it:free",
    ],
    "triage": [
        "nvidia/nemotron-3.5-lightning:free",
        "liquid/lfm-3-1.7b:free",
        "openrouter/free",
    ],
    "stt": [
        "inworld/realtime-stt-1.5",
    ],
    "tts": [
        "inworld-ai/realtime-tts-2-flash",
    ],
    "embed": [
        "nvidia/nemotron-3.5-embed-8b",
    ],
}


def _parse_camera_sources(raw: str | list[str | int] | None) -> list[str | int]:
    """Parse JARVIS_CAMERA_SOURCES from env string or list into list[str | int]."""
    if raw is None:
        return [0]
    if isinstance(raw, list):
        items = raw
    else:
        text = raw.strip()
        if not text:
            return [0]
        if text.startswith("["):
            try:
                parsed = json.loads(text)
                if isinstance(parsed, list):
                    items = parsed
                else:
                    items = [text]
            except json.JSONDecodeError:
                items = [part.strip() for part in text.split(",") if part.strip()]
        else:
            items = [part.strip() for part in text.split(",") if part.strip()]

    result: list[str | int] = []
    for item in items:
        if isinstance(item, int):
            result.append(item)
            continue
        s = str(item).strip()
        if not s:
            continue
        try:
            result.append(int(s))
        except ValueError:
            result.append(s)
    return result or [0]


def _load_env_map() -> dict[str, str]:
    """Load .env and .env.local from repo root, with os.environ taking precedence."""
    merged: dict[str, str] = {}
    env_files = [REPO_ROOT / ".env", REPO_ROOT / ".env.local"]
    for env_file in env_files:
        if not env_file.is_file():
            continue
        if dotenv_values is not None:
            values = dotenv_values(env_file)
            for k, v in values.items():
                if k and v is not None:
                    merged[k] = v
        else:
            for line in env_file.read_text(encoding="utf-8").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                merged[k.strip()] = v.strip().strip('"').strip("'")
    for k, v in os.environ.items():
        merged[k] = v
    return merged


class Settings(BaseModel):
    """Runtime settings for PROJECT J.A.R.V.I.S."""

    host: str = "127.0.0.1"
    port: int = 8765
    db_path: Path = Field(default_factory=lambda: BACKEND_DIR / "jarvis.db")
    forged_tools_dir: Path = Field(default_factory=lambda: BACKEND_DIR / "forged_tools")
    worktrees_dir: Path = Field(default_factory=lambda: BACKEND_DIR / ".worktrees")
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    gemini_api_key: str = ""
    gemini_gemma_model: str = "gemma-4-26b-a4b-it"
    gemini_live_model: str = "models/gemini-4-live"
    serpapi_api_key: str = ""
    mem0_api_key: str = ""
    chrome_cdp_url: str = "http://127.0.0.1:9222"
    api_token: str = ""
    enable_hotkey: bool = True
    camera_sources: list[str | int] = Field(default_factory=lambda: [0])
    swarm_models: dict[str, list[str]] = Field(
        default_factory=lambda: {k: list(v) for k, v in SWARM_MODELS.items()}
    )

    @classmethod
    def from_env(cls) -> "Settings":
        """Construct Settings from OS environment, .env.local, and .env at repo root."""
        env = _load_env_map()

        def _get(key: str, default: str = "") -> str:
            return env.get(key, default)

        def _path(key: str, default: Path) -> Path:
            raw = env.get(key)
            if not raw:
                return default
            p = Path(raw)
            return p if p.is_absolute() else (REPO_ROOT / p)

        port_raw = _get("JARVIS_PORT", _get("PORT", "8765"))
        try:
            port = int(port_raw)
        except ValueError:
            port = 8765

        kwargs: dict[str, Any] = {
            "host": _get("JARVIS_HOST", "127.0.0.1") or "127.0.0.1",
            "port": port,
            "db_path": _path("JARVIS_DB_PATH", BACKEND_DIR / "jarvis.db"),
            "forged_tools_dir": _path(
                "JARVIS_FORGED_TOOLS_DIR", BACKEND_DIR / "forged_tools"
            ),
            "worktrees_dir": _path("JARVIS_WORKTREES_DIR", BACKEND_DIR / ".worktrees"),
            "openrouter_api_key": _get("OPENROUTER_API_KEY", ""),
            "openrouter_base_url": _get(
                "OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1"
            )
            or "https://openrouter.ai/api/v1",
            "gemini_api_key": _get("GEMINI_API_KEY", ""),
            "gemini_gemma_model": _get("GEMINI_GEMMA_MODEL", "gemma-4-26b-a4b-it")
            or "gemma-4-26b-a4b-it",
            "gemini_live_model": _get("GEMINI_LIVE_MODEL", "models/gemini-4-live")
            or "models/gemini-4-live",
            "serpapi_api_key": _get("SERPAPI_API_KEY", ""),
            "mem0_api_key": _get("MEM0_API_KEY", ""),
            "chrome_cdp_url": _get("CHROME_CDP_URL", "http://127.0.0.1:9222")
            or "http://127.0.0.1:9222",
            "api_token": _get("JARVIS_API_TOKEN", ""),
            "enable_hotkey": _get("JARVIS_ENABLE_HOTKEY", "true").lower()
            not in {"0", "false", "no", "off"},
            "camera_sources": _parse_camera_sources(env.get("JARVIS_CAMERA_SOURCES")),
        }
        return cls(**kwargs)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings.from_env()


def reset_settings_cache() -> None:
    """Clear cached Settings singleton (useful in tests)."""
    get_settings.cache_clear()


_BLOCKED_HOSTS: frozenset[str] = frozenset(
    {"169.254.169.254", "metadata.google.internal"}
)


def validate_url(
    url: str, allowed_schemes: tuple[str, ...] = ("http", "https")
) -> str:
    """Validate that url uses an allowed scheme, has a valid host, and no control chars."""
    if not isinstance(url, str):
        raise ValueError("URL must be a string.")
    cleaned = url.strip()
    if not cleaned:
        raise ValueError("URL must not be empty.")
    if any(ch.isspace() or ord(ch) < 32 for ch in cleaned):
        raise ValueError("URL must not contain whitespace or control characters.")
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    allowed = tuple(s.lower() for s in allowed_schemes)
    if scheme not in allowed:
        raise ValueError(
            f"Unsupported URL scheme '{scheme}'; allowed: {', '.join(allowed)}."
        )
    hostname = (parsed.hostname or "").lower()
    if not parsed.netloc or not hostname:
        raise ValueError("URL must include a valid hostname.")
    if hostname in _BLOCKED_HOSTS:
        raise ValueError(f"Blocked metadata host: '{hostname}'.")
    return cleaned
