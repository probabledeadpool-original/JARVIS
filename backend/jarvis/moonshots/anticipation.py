"""Feature 16 — Predictive Pre-Loading / Anticipation Engine."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm
from ..memory import MemoryLayer


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AnticipationEngine:
    """Pre-computes concise context briefings from routines and high-priority loops."""

    def __init__(
        self,
        db: Database,
        memory: MemoryLayer,
        swarm: OpenRouterSwarm,
        event_bus: EventBus,
    ) -> None:
        self.db = db
        self.memory = memory
        self.swarm = swarm
        self.event_bus = event_bus
        self._briefing_cache: dict[str, dict[str, Any]] = {}

    async def register_routine(
        self,
        title: str,
        cron_or_time: str,
        action_type: str,
        payload: dict[str, Any],
    ) -> dict[str, Any]:
        """Register a recurring or scheduled routine in SQLite."""
        return await self.db.add_routine(
            title=title,
            cron_or_time=cron_or_time,
            action_type=action_type,
            payload=payload,
            enabled=True,
        )

    async def precompute_upcoming(self) -> list[dict[str, Any]]:
        """Inspect enabled routines and P1/P2 open loops, pre-computing briefings."""
        routines = await self.db.list_routines(enabled_only=True)
        open_loops = await self.db.list_open_loops(status="open", limit=50)
        high_priority = [
            loop for loop in open_loops if loop.get("priority") in ("P1", "P2")
        ]

        loop_lines = [
            f"- [{loop.get('priority', 'P2')}] {loop.get('title', '')}: {loop.get('summary', '')[:120]}"
            for loop in high_priority[:5]
        ]
        loop_context = "\n".join(loop_lines) if loop_lines else "No P1/P2 open loops."

        briefings: list[dict[str, Any]] = []
        for routine in routines:
            prompt = (
                f"Pre-compute a concise 2-sentence operational briefing for routine '{routine['title']}' "
                f"(schedule: {routine['cron_or_time']}, action: {routine['action_type']}).\n"
                f"High-priority open loops:\n{loop_context}"
            )
            resp = await self.swarm.chat(
                tier="voice_fast",
                messages=[
                    {
                        "role": "system",
                        "content": "You are J.A.R.V.I.S. Provide crisp, actionable pre-briefings.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.3,
                max_tokens=256,
            )
            briefing_text = resp.content.strip()
            now = _utc_now()
            await self.db.update_routine(routine["id"], last_run_at=now)
            await self.memory.add_memory(
                text=briefing_text,
                user_id="anticipation",
                metadata={
                    "routine_id": routine["id"],
                    "title": routine["title"],
                    "action_type": routine["action_type"],
                    "computed_at": now,
                },
            )
            entry = {
                "routine_id": routine["id"],
                "title": routine["title"],
                "action_type": routine["action_type"],
                "briefing": briefing_text,
                "high_priority_loops": len(high_priority),
                "computed_at": now,
            }
            self._briefing_cache[f"routine:{routine['id']}"] = entry
            briefings.append(entry)

            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.ROUTINE_EXECUTED,
                    source="anticipation",
                    payload=entry,
                )
            )

        if not routines and high_priority:
            resp = await self.swarm.chat(
                tier="voice_fast",
                messages=[
                    {
                        "role": "system",
                        "content": "You are J.A.R.V.I.S. Summarize urgent open loops concisely.",
                    },
                    {"role": "user", "content": f"Urgent open loops:\n{loop_context}"},
                ],
                temperature=0.3,
                max_tokens=256,
            )
            now = _utc_now()
            entry = {
                "routine_id": None,
                "title": "High-Priority Open Loops Briefing",
                "action_type": "precompute_loops",
                "briefing": resp.content.strip(),
                "high_priority_loops": len(high_priority),
                "computed_at": now,
            }
            await self.memory.add_memory(
                text=entry["briefing"],
                user_id="anticipation",
                metadata={"type": "open_loops_briefing", "computed_at": now},
            )
            self._briefing_cache["open_loops"] = entry
            briefings.append(entry)
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.ROUTINE_EXECUTED,
                    source="anticipation",
                    payload=entry,
                )
            )

        return briefings

    def get_cached_briefings(self) -> list[dict[str, Any]]:
        """Return currently cached pre-computed briefings."""
        return list(self._briefing_cache.values())
