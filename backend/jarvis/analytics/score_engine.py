"""Score & Trend Engine (Feature 8) for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import logging
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm
from ..memory import MemoryLayer

logger = logging.getLogger(__name__)


def _compute_stats_pandas(values: list[float]) -> dict[str, Any]:
    """Compute trend statistics using pandas Series."""
    import pandas as pd  # type: ignore[import-not-found]

    series = pd.Series(values, dtype="float64")
    count = int(series.count())
    latest = float(series.iloc[-1])
    previous = float(series.iloc[-2]) if count >= 2 else None
    delta = (latest - previous) if previous is not None else 0.0
    if previous is not None and previous != 0:
        pct_change = round((delta / abs(previous)) * 100.0, 2)
    else:
        pct_change = 0.0

    return {
        "count": count,
        "latest": round(latest, 4),
        "previous": round(previous, 4) if previous is not None else None,
        "delta": round(delta, 4),
        "pct_change": pct_change,
        "average": round(float(series.mean()), 4),
        "min": round(float(series.min()), 4),
        "max": round(float(series.max()), 4),
        "engine": "pandas",
    }


def _compute_stats_python(values: list[float]) -> dict[str, Any]:
    """Pure-Python fallback for trend statistics when pandas is unavailable."""
    count = len(values)
    latest = float(values[-1])
    previous = float(values[-2]) if count >= 2 else None
    delta = (latest - previous) if previous is not None else 0.0
    if previous is not None and previous != 0:
        pct_change = round((delta / abs(previous)) * 100.0, 2)
    else:
        pct_change = 0.0

    return {
        "count": count,
        "latest": round(latest, 4),
        "previous": round(previous, 4) if previous is not None else None,
        "delta": round(delta, 4),
        "pct_change": pct_change,
        "average": round(sum(values) / count, 4),
        "min": round(min(values), 4),
        "max": round(max(values), 4),
        "engine": "python",
    }


def _compute_stats(values: list[float]) -> dict[str, Any]:
    if not values:
        return {
            "count": 0,
            "latest": None,
            "previous": None,
            "delta": 0.0,
            "pct_change": 0.0,
            "average": None,
            "min": None,
            "max": None,
            "direction": "insufficient_data",
            "engine": "none",
        }

    try:
        stats = _compute_stats_pandas(values)
    except ImportError:
        stats = _compute_stats_python(values)

    if stats["count"] < 2:
        stats["direction"] = "insufficient_data"
    elif stats["delta"] > 0:
        stats["direction"] = "up"
    elif stats["delta"] < 0:
        stats["direction"] = "down"
    else:
        stats["direction"] = "flat"
    return stats


class ScoreTrendEngine:
    """Logs numeric scores/metrics and synthesizes quantitative trends with memory context."""

    def __init__(
        self,
        db: Database | None = None,
        memory: MemoryLayer | None = None,
        swarm: OpenRouterSwarm | None = None,
        event_bus: EventBus | None = None,
    ) -> None:
        self.db = db or Database()
        self.memory = memory or MemoryLayer(db=self.db)
        self.swarm = swarm or OpenRouterSwarm()
        self.event_bus = event_bus or EventBus()

    async def log_score(
        self,
        category: str,
        name: str,
        value: float,
        unit: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        """Persist a metric to SQLite, emit METRIC_LOGGED, and store meaningful notes in memory."""
        await self.db.init()
        metric = await self.db.add_metric(
            category=category,
            name=name,
            value=value,
            unit=unit,
            notes=notes,
        )

        memory_stored = False
        clean_notes = notes.strip()
        if clean_notes:
            unit_suffix = f" {unit}" if unit else ""
            memory_text = (
                f"Metric [{category}] {name}: {value}{unit_suffix}. Note: {clean_notes}"
            )
            await self.memory.add_memory(
                memory_text,
                metadata={
                    "kind": "metric_note",
                    "metric_id": metric["id"],
                    "category": category,
                    "name": name,
                    "value": float(value),
                    "unit": unit,
                },
            )
            memory_stored = True

        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.METRIC_LOGGED,
                source="score_engine",
                payload={**metric, "memory_stored": memory_stored},
            )
        )
        return {**metric, "memory_stored": memory_stored}

    async def analyze_trends(
        self,
        category: str | None = None,
        name: str | None = None,
    ) -> dict[str, Any]:
        """Compute quantitative trends (pandas/Python) and fuse with Mem0 context via master LLM."""
        await self.db.init()
        clauses: list[str] = []
        params: list[Any] = []
        if category:
            clauses.append("category = ?")
            params.append(category)
        if name:
            clauses.append("name = ?")
            params.append(name)

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = await self.db.execute(
            f"SELECT * FROM metrics {where} ORDER BY id ASC",
            tuple(params),
        )

        values = [float(r["value"]) for r in rows]
        stats = _compute_stats(values)

        query_terms = " ".join(part for part in (category, name) if part) or "score metric trend"
        memory_context = await self.memory.search_memory(query_terms, limit=5)

        if not rows:
            return {
                "category": category,
                "name": name,
                "stats": stats,
                "series": [],
                "memory_context": memory_context,
                "insight": "No metrics recorded yet for the requested filter.",
            }

        mem_snippets = [m.get("text", "") for m in memory_context if m.get("text")]
        note_snippets = [
            f"{r.get('created_at', '')}: {r.get('notes', '')}"
            for r in rows[-5:]
            if r.get("notes")
        ]

        prompt = (
            "Analyze this quantitative score trend and qualitative context in 2-3 crisp sentences.\n"
            f"Filter: category={category or 'all'}, name={name or 'all'}\n"
            f"Stats: {stats}\n"
            f"Recent metric notes: {note_snippets}\n"
            f"Episodic memory context: {mem_snippets}"
        )
        resp = await self.swarm.chat(
            tier="master",
            messages=[
                {
                    "role": "system",
                    "content": "You are J.A.R.V.I.S. analytics. Give a concise, actionable insight.",
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=220,
        )

        if resp.fallback:
            direction = stats["direction"]
            label = name or category or "metric"
            if direction == "insufficient_data":
                insight = (
                    f"{label}: 1 entry logged (latest={stats['latest']}). "
                    "Log another entry to establish a trend."
                )
            else:
                insight = (
                    f"{label} is trending {direction}: latest {stats['latest']} "
                    f"(delta {stats['delta']:+g}, {stats['pct_change']:+.2f}%, "
                    f"avg {stats['average']}, range {stats['min']}..{stats['max']})."
                )
        else:
            insight = resp.content.strip()

        return {
            "category": category,
            "name": name,
            "stats": stats,
            "series": [
                {
                    "id": r["id"],
                    "category": r["category"],
                    "name": r["name"],
                    "value": r["value"],
                    "unit": r["unit"],
                    "notes": r["notes"],
                    "created_at": r["created_at"],
                }
                for r in rows
            ],
            "memory_context": memory_context,
            "insight": insight,
        }
