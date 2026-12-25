"""Feature 22 — Voice-Controlled OS & Clipboard Memory."""

from __future__ import annotations

import asyncio
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent

_URL_RE = re.compile(r"^https?://\S+$", re.IGNORECASE)
_TRACE_RE = re.compile(
    r"(Traceback \(most recent call last\):|File \".*\", line \d+|^\w*(?:Error|Exception):)",
    re.MULTILINE,
)
_CODE_RE = re.compile(
    r"(\b(?:async\s+def|def|class|import|from|function|const|let|var|return)\b|=>|\{\s*\n)",
)


def classify_clipboard_content(content: str) -> str:
    """Auto-classify clipboard text as url, error_trace, code, or text."""
    stripped = content.strip()
    if _URL_RE.match(stripped):
        return "url"
    if _TRACE_RE.search(stripped):
        return "error_trace"
    if _CODE_RE.search(stripped):
        return "code"
    return "text"


class ClipboardMemory:
    """Captures, auto-classifies, polls, and searches 24-hour clipboard history."""

    def __init__(self, db: Database, event_bus: EventBus) -> None:
        self.db = db
        self.event_bus = event_bus
        self._last_polled_content: str | None = None

    async def capture_item(
        self,
        content: str,
        kind: str | None = None,
        tags: list[str] | None = None,
    ) -> dict[str, Any]:
        """Classify and persist a clipboard item, then emit CLIPBOARD_CAPTURED."""
        resolved_kind = kind or classify_clipboard_content(content)
        resolved_tags = tags or []
        item = await self.db.add_clipboard_item(
            content=content,
            kind=resolved_kind,
            tags=resolved_tags,
        )
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.CLIPBOARD_CAPTURED,
                source="clipboard_memory",
                payload={
                    "id": item["id"],
                    "kind": resolved_kind,
                    "preview": item["preview"],
                    "tags": resolved_tags,
                },
            )
        )
        return item

    async def search(self, query: str, limit: int = 10) -> list[dict[str, Any]]:
        """Search clipboard history from the last 24 hours."""
        cutoff = (datetime.now(timezone.utc) - timedelta(hours=24)).isoformat()
        q = query.strip()
        if not q:
            return await self.db.execute(
                "SELECT * FROM clipboard_history WHERE created_at >= ? ORDER BY id DESC LIMIT ?",
                (cutoff, limit),
            )
        pattern = f"%{q}%"
        return await self.db.execute(
            """
            SELECT * FROM clipboard_history
            WHERE created_at >= ?
              AND (content LIKE ? OR preview LIKE ? OR tags LIKE ? OR kind LIKE ?)
            ORDER BY id DESC LIMIT ?
            """,
            (cutoff, pattern, pattern, pattern, pattern, limit),
        )

    async def poll_once(self) -> dict[str, Any] | None:
        """Read the OS clipboard via pyperclip if available and capture new content."""
        try:
            import pyperclip  # type: ignore[import-not-found]
        except ImportError:
            return None

        text = await asyncio.to_thread(pyperclip.paste)
        if not isinstance(text, str) or not text.strip():
            return None
        if text == self._last_polled_content:
            return None

        self._last_polled_content = text
        return await self.capture_item(text)
