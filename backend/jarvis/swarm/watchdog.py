"""Feature 10: Swarm Watchdog for stall, permission gate, and error-loop detection."""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from pathlib import Path
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent

_COMPLETION_RE = re.compile(
    r"(?:\[done\]|task_complete|completed successfully|finished successfully|"
    r"all tests passed|exited with code 0|\bsuccessfully completed\b)",
    re.IGNORECASE,
)

_PERMISSION_RE = re.compile(
    r"(?:\[y/n\]|\[Y/n\]|\[y/N\]|\(y/n\)|\bY/n\b|"
    r"\bContinue\?\s*$|\bProceed\?\s*$|\bAre you sure\?|\bApprove\?|"
    r"Press Enter to continue)",
    re.IGNORECASE,
)

_ERROR_LINE_RE = re.compile(
    r"(?:\berror\b|\bexception\b|\btraceback\b|\bfailed\b|\bfatal\b|\berrno\b)",
    re.IGNORECASE,
)

_TIMESTAMP_PREFIX_RE = re.compile(
    r"^\s*(?:\[\d{2,4}[-/:T\s\d.,Z]+\]|\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?Z?)\s*"
)


def _normalize_error_line(line: str) -> str:
    cleaned = _TIMESTAMP_PREFIX_RE.sub("", line).strip()
    return re.sub(r"\s+", " ", cleaned)


def _read_tail_lines(path: Path, max_lines: int) -> list[str]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    lines = text.splitlines()
    return lines[-max_lines:] if max_lines > 0 else lines


class SwarmWatchdog:
    """Monitors swarm agent logs for completion, permission gates, and 3x error loops."""

    def __init__(self, db: Database, event_bus: EventBus) -> None:
        self.db = db
        self.event_bus = event_bus

    def inspect_log_lines(self, job_id: int, lines: list[str]) -> dict[str, Any]:
        """Inspect log lines for completion markers, permission gates, or 3x error loops."""
        completed = False
        permission_gate = False
        permission_prompt: str | None = None
        error_counts: Counter[str] = Counter()

        for raw in lines:
            line = raw.strip()
            if not line:
                continue
            if _COMPLETION_RE.search(line):
                completed = True
            if _PERMISSION_RE.search(line):
                permission_gate = True
                permission_prompt = line
            if _ERROR_LINE_RE.search(line):
                norm = _normalize_error_line(line)
                if norm:
                    error_counts[norm] += 1

        repeated_error: str | None = None
        for err_text, count in error_counts.items():
            if count >= 3:
                repeated_error = err_text
                break
        error_loop = repeated_error is not None

        if error_loop:
            status = "error_loop"
        elif permission_gate:
            status = "permission_gate"
        elif completed:
            status = "completed"
        else:
            status = "running"

        return {
            "job_id": job_id,
            "status": status,
            "completed": completed,
            "permission_gate": permission_gate,
            "permission_prompt": permission_prompt,
            "error_loop": error_loop,
            "repeated_error": repeated_error,
            "alert_needed": completed or permission_gate or error_loop,
        }

    async def tail_and_check(
        self, job_id: int, log_path: Path, max_lines: int = 200
    ) -> dict[str, Any]:
        """Read log_path non-blockingly and emit alerts only on actionable conditions."""
        lines = await asyncio.to_thread(_read_tail_lines, Path(log_path), max_lines)
        result = self.inspect_log_lines(job_id, lines)

        if not result["alert_needed"]:
            return result

        if result["error_loop"]:
            err = result["repeated_error"] or "repeated_error"
            await self.db.update_swarm_job(job_id, status="stalled", last_error=err)
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SWARM_JOB_UPDATED,
                    source="swarm_watchdog",
                    payload={"job_id": job_id, "status": "stalled", "error": err},
                )
            )
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.ERROR,
                    source="swarm_watchdog",
                    payload={
                        "job_id": job_id,
                        "error": f"3x repeated error loop: {err}",
                    },
                )
            )
        elif result["permission_gate"]:
            await self.db.update_swarm_job(job_id, status="waiting_permission")
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SWARM_JOB_UPDATED,
                    source="swarm_watchdog",
                    payload={
                        "job_id": job_id,
                        "status": "waiting_permission",
                        "prompt": result["permission_prompt"],
                    },
                )
            )
        elif result["completed"]:
            await self.db.update_swarm_job(job_id, status="completed")
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.SWARM_JOB_UPDATED,
                    source="swarm_watchdog",
                    payload={"job_id": job_id, "status": "completed"},
                )
            )

        return result
