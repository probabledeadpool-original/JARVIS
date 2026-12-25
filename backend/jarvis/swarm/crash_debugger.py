"""Feature 13: Zero-Copy Crash Debugger pairing stack traces with git diff."""

from __future__ import annotations

import asyncio
import json
import re
import subprocess
from pathlib import Path
from typing import Any

from ..config import REPO_ROOT
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

_CRASH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Traceback \(most recent call last\):"),
    re.compile(r"500 Internal Server Error", re.IGNORECASE),
    re.compile(r"\bHTTP/1\.[01]\"\s+500\b"),
    re.compile(
        r"(?:Unhandled Runtime Error|Application error: a client-side exception|"
        r"Failed to compile|Hydration failed|NEXT_NOT_FOUND|ELIFECYCLE|"
        r"\b(?:ReferenceError|TypeError|SyntaxError)\s*:)",
        re.IGNORECASE,
    ),
)


def _git_diff(repo_root: Path) -> str:
    res = subprocess.run(
        ["git", "diff"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout if res.returncode == 0 else ""


class CrashDebugger:
    """Detects runtime/build crashes and synthesizes root cause + exact patch."""

    def __init__(self, swarm: OpenRouterSwarm, event_bus: EventBus) -> None:
        self.swarm = swarm
        self.event_bus = event_bus

    def scan_log_chunk(self, chunk: str) -> bool:
        """Return True if chunk contains a Python traceback, HTTP 500, or Next/Node error."""
        if not chunk:
            return False
        return any(pattern.search(chunk) for pattern in _CRASH_PATTERNS)

    async def analyze_crash(
        self,
        trace_text: str,
        repo_root: Path | None = None,
        source_command: str = "uvicorn",
    ) -> dict[str, Any]:
        """Pair crash trace_text with latest git diff and ask master LLM for a patch."""
        root = Path(repo_root) if repo_root is not None else REPO_ROOT
        git_diff = await asyncio.to_thread(_git_diff, root)

        prompt = (
            f"Source command: {source_command}\n\n"
            f"Crash trace:\n```\n{trace_text[:8000]}\n```\n\n"
            f"Latest git diff:\n```diff\n{git_diff[:8000]}\n```\n\n"
            "Return JSON with keys: root_cause (string) and exact_patch (string)."
        )
        resp = await self.swarm.chat(
            tier="master",
            messages=[
                {
                    "role": "system",
                    "content": "You are a principal debugging engineer. Respond in JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            json_mode=True,
        )

        root_cause = resp.content
        exact_patch = ""
        try:
            parsed = json.loads(resp.content)
            if isinstance(parsed, dict):
                root_cause = str(
                    parsed.get("root_cause")
                    or parsed.get("summary")
                    or resp.content
                )
                exact_patch = str(parsed.get("exact_patch") or "")
        except json.JSONDecodeError:
            pass

        detected = self.scan_log_chunk(trace_text)
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.ERROR,
                source="crash_debugger",
                payload={
                    "source_command": source_command,
                    "detected": detected,
                    "root_cause": root_cause[:300],
                },
            )
        )

        return {
            "source_command": source_command,
            "detected": detected,
            "root_cause": root_cause,
            "exact_patch": exact_patch,
            "git_diff_included": bool(git_diff.strip()),
            "model": resp.model,
            "fallback": resp.fallback,
        }
