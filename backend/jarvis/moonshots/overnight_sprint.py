"""Feature 17 — Overnight Autonomous Sprint Mode for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import json
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm


def _parse_subtasks(raw_content: str, goal: str, cap: int) -> list[str]:
    try:
        parsed = json.loads(raw_content)
        if isinstance(parsed, dict) and isinstance(parsed.get("subtasks"), list):
            items = [str(x).strip() for x in parsed["subtasks"] if str(x).strip()]
            if items:
                return items[:cap]
        if isinstance(parsed, list):
            items = [str(x).strip() for x in parsed if str(x).strip()]
            if items:
                return items[:cap]
    except Exception:
        pass
    return [f"Step {i + 1}: Progress toward '{goal}'" for i in range(cap)]


class OvernightSprintManager:
    """Plans and executes capped autonomous sprint iterations and morning reports."""

    def __init__(
        self,
        db: Database,
        swarm: OpenRouterSwarm,
        event_bus: EventBus,
    ) -> None:
        self.db = db
        self.swarm = swarm
        self.event_bus = event_bus

    async def start_sprint(
        self,
        goal: str,
        max_iterations: int = 5,
        branch: str = "jarvis/overnight-sprint",
    ) -> dict[str, Any]:
        """Plan subtasks, create a swarm_job, run capped iterations, and build summary."""
        cap = max(1, min(int(max_iterations), 20))
        plan_resp = await self.swarm.chat(
            tier="master",
            messages=[
                {
                    "role": "system",
                    "content": 'Return JSON {"subtasks": ["..."]} with at most the requested number of concrete engineering subtasks.',
                },
                {
                    "role": "user",
                    "content": f"Goal: {goal}\nMax subtasks: {cap}\nTarget branch: {branch}",
                },
            ],
            json_mode=True,
            max_tokens=512,
        )
        subtasks = _parse_subtasks(plan_resp.content, goal, cap)

        job = await self.db.add_swarm_job(
            task=goal,
            branch=branch,
            status="running",
        )
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SWARM_JOB_UPDATED,
                source="overnight_sprint",
                payload={
                    "job_id": job["id"],
                    "status": "running",
                    "branch": branch,
                    "goal": goal,
                    "planned_subtasks": len(subtasks),
                },
            )
        )

        iteration_logs: list[dict[str, Any]] = []
        for idx, subtask in enumerate(subtasks[:cap], start=1):
            step_resp = await self.swarm.chat(
                tier="master",
                messages=[
                    {
                        "role": "system",
                        "content": "Execute the assigned sprint subtask and return a concise status + diff note.",
                    },
                    {
                        "role": "user",
                        "content": f"Goal: {goal}\nIteration {idx}/{cap}: {subtask}",
                    },
                ],
                max_tokens=384,
            )
            iteration_logs.append(
                {
                    "iteration": idx,
                    "subtask": subtask,
                    "outcome": step_resp.content.strip(),
                }
            )

        summary_resp = await self.swarm.chat(
            tier="master",
            messages=[
                {
                    "role": "system",
                    "content": "Write a crisp executive morning summary and diff report for the completed overnight sprint.",
                },
                {
                    "role": "user",
                    "content": (
                        f"Goal: {goal}\nBranch: {branch}\n"
                        f"Completed iterations: {len(iteration_logs)}\n"
                        f"Details: {json.dumps(iteration_logs)[:1500]}"
                    ),
                },
            ],
            max_tokens=512,
        )
        morning_summary = summary_resp.content.strip()
        diff_report = "\n".join(
            f"[{item['iteration']}] {item['subtask']} -> {item['outcome'][:140]}"
            for item in iteration_logs
        )

        updated_job = await self.db.update_swarm_job(job["id"], status="completed")
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SWARM_JOB_UPDATED,
                source="overnight_sprint",
                payload={
                    "job_id": job["id"],
                    "status": "completed",
                    "branch": branch,
                    "iterations_completed": len(iteration_logs),
                },
            )
        )

        return {
            "job_id": job["id"],
            "job": updated_job or job,
            "goal": goal,
            "branch": branch,
            "status": "completed",
            "max_iterations": cap,
            "iterations_completed": len(iteration_logs),
            "subtasks": subtasks,
            "iterations": iteration_logs,
            "morning_summary": morning_summary,
            "diff_report": diff_report,
        }
