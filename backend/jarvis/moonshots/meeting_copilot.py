"""Feature 18 — Live Meeting / Lecture Ghost Copilot."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

_ACTION_PATTERN = re.compile(
    r"\b(action item|todo|follow up|follow-up|need to|will send|deadline|due by|assign)\b",
    re.IGNORECASE,
)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class MeetingCopilot:
    """Tracks live transcripts, extracts action items, and whispers HUD insights."""

    def __init__(
        self,
        db: Database,
        swarm: OpenRouterSwarm,
        event_bus: EventBus,
    ) -> None:
        self.db = db
        self.swarm = swarm
        self.event_bus = event_bus
        self._active: bool = False
        self._session_title: str = ""
        self._started_at: str | None = None
        self._transcript: list[dict[str, Any]] = []
        self._action_items: list[dict[str, Any]] = []
        self._whispers: list[dict[str, Any]] = []

    async def start_session(self, title: str) -> dict[str, Any]:
        """Start a new live meeting or lecture copilot session."""
        self._active = True
        self._session_title = title.strip() or "Untitled Session"
        self._started_at = _utc_now()
        self._transcript = []
        self._action_items = []
        self._whispers = []

        info = {
            "active": True,
            "title": self._session_title,
            "started_at": self._started_at,
        }
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="meeting_copilot",
                payload={"event": "session_started", **info},
            )
        )
        return info

    async def stop_session(self) -> dict[str, Any]:
        """Stop the active meeting session and return session statistics."""
        summary = {
            "active": False,
            "title": self._session_title,
            "started_at": self._started_at,
            "stopped_at": _utc_now(),
            "transcript_chunks": len(self._transcript),
            "action_items_count": len(self._action_items),
            "whispers_count": len(self._whispers),
        }
        self._active = False
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="meeting_copilot",
                payload={"event": "session_stopped", **summary},
            )
        )
        return summary

    async def ingest_transcript_chunk(self, speaker: str, text: str) -> dict[str, Any]:
        """Append a transcript chunk, extract action items, and generate a HUD whisper."""
        if not self._active:
            await self.start_session("Live Session")

        chunk = {
            "speaker": speaker,
            "text": text,
            "timestamp": _utc_now(),
        }
        self._transcript.append(chunk)
        if len(self._transcript) > 500:
            self._transcript = self._transcript[-500:]

        created_loops: list[dict[str, Any]] = []
        if _ACTION_PATTERN.search(text):
            loop = await self.db.add_open_loop(
                source="meeting_copilot",
                sender=speaker,
                title=f"[{self._session_title}] {text[:80]}",
                summary=text,
                priority="P2",
                raw_payload=chunk,
            )
            created_loops.append(loop)
            self._action_items.append(loop)
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.OPEN_LOOP_CREATED,
                    source="meeting_copilot",
                    payload={"open_loop": loop, "session": self._session_title},
                )
            )

        recent_context = "\n".join(
            f"{c['speaker']}: {c['text']}" for c in self._transcript[-5:]
        )
        resp = await self.swarm.chat(
            tier="voice_fast",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are J.A.R.V.I.S. Ghost Copilot. Give ONE sharp, concise HUD whisper: "
                        "either a clarifying question to ask or a quick fact-check note."
                    ),
                },
                {
                    "role": "user",
                    "content": f"Session: {self._session_title}\nRecent transcript:\n{recent_context}",
                },
            ],
            temperature=0.3,
            max_tokens=160,
        )
        whisper = resp.content.strip()
        self._whispers.append({"whisper": whisper, "timestamp": chunk["timestamp"]})

        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.VOICE_RESPONSE,
                source="meeting_copilot",
                payload={
                    "session": self._session_title,
                    "whisper": whisper,
                    "speaker": speaker,
                },
            )
        )

        return {
            "session_title": self._session_title,
            "speaker": speaker,
            "text": text,
            "whisper": whisper,
            "action_items": created_loops,
        }
