"""Async SQLite (WAL mode) persistence layer for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import get_settings


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if row is None:
        return None
    return dict(row)


def _rows_to_list(rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    return [dict(r) for r in rows]


_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS metrics (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    category TEXT NOT NULL,
    name TEXT NOT NULL,
    value REAL NOT NULL,
    unit TEXT NOT NULL DEFAULT '',
    notes TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS open_loops (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    sender TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL,
    summary TEXT NOT NULL DEFAULT '',
    priority TEXT NOT NULL DEFAULT 'P3' CHECK (priority IN ('P1','P2','P3','P4','P5')),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','done','dismissed')),
    due_at TEXT,
    raw_payload TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS anomaly_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    camera_id TEXT NOT NULL,
    label TEXT NOT NULL,
    confidence REAL NOT NULL DEFAULT 0.0,
    summary TEXT NOT NULL DEFAULT '',
    image_b64 TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS swarm_jobs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task TEXT NOT NULL,
    branch TEXT NOT NULL DEFAULT '',
    worktree_path TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'pending',
    pid INTEGER,
    last_error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS clipboard_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'text',
    content TEXT NOT NULL,
    preview TEXT NOT NULL DEFAULT '',
    tags TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS pulse_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    kind TEXT NOT NULL,
    target TEXT NOT NULL,
    condition TEXT NOT NULL DEFAULT '',
    last_value TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS forged_tools (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    script_path TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS routines (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    title TEXT NOT NULL,
    cron_or_time TEXT NOT NULL,
    action_type TEXT NOT NULL,
    payload TEXT NOT NULL DEFAULT '{}',
    enabled INTEGER NOT NULL DEFAULT 1,
    last_run_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_metrics_category ON metrics(category, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_open_loops_status ON open_loops(status, priority, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_anomaly_events_created ON anomaly_events(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_swarm_jobs_status ON swarm_jobs(status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_clipboard_created ON clipboard_history(created_at DESC);
"""


class Database:
    """Async-first SQLite wrapper using WAL mode and asyncio.to_thread."""

    def __init__(self, db_path: Path | str | None = None) -> None:
        resolved = Path(db_path) if db_path is not None else get_settings().db_path
        self.db_path = resolved
        self._conn: sqlite3.Connection | None = None
        self._lock = threading.Lock()

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            if str(self.db_path) != ":memory:":
                self.db_path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(
                str(self.db_path),
                check_same_thread=False,
                isolation_level=None,
            )
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute("PRAGMA foreign_keys=ON;")
            conn.executescript(_SCHEMA_SQL)
            self._conn = conn
        return self._conn

    def _run_sync(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            conn = self._get_conn()
            return fn(conn, *args, **kwargs)

    async def _run(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        return await asyncio.to_thread(self._run_sync, fn, *args, **kwargs)

    async def init(self) -> None:
        """Initialize database connection, enable WAL mode, and create all tables."""

        def _init_schema(conn: sqlite3.Connection) -> None:
            conn.executescript(_SCHEMA_SQL)

        await self._run(_init_schema)

    async def close(self) -> None:
        """Close the underlying SQLite connection."""

        def _close() -> None:
            with self._lock:
                if self._conn is not None:
                    self._conn.close()
                    self._conn = None

        await asyncio.to_thread(_close)

    async def execute(
        self, sql: str, params: tuple[Any, ...] = ()
    ) -> list[dict[str, Any]]:
        """Execute an arbitrary SQL statement and return fetched rows as dicts."""

        def _exec(conn: sqlite3.Connection) -> list[dict[str, Any]]:
            cur = conn.execute(sql, params)
            if cur.description is None:
                return []
            return _rows_to_list(cur.fetchall())

        return await self._run(_exec)

    # ------------------------------------------------------------------
    # Generic helpers
    # ------------------------------------------------------------------
    async def _insert(self, table: str, values: dict[str, Any]) -> dict[str, Any]:
        cols = ", ".join(values.keys())
        placeholders = ", ".join("?" for _ in values)
        params = tuple(values.values())

        def _do(conn: sqlite3.Connection) -> dict[str, Any]:
            cur = conn.execute(
                f"INSERT INTO {table} ({cols}) VALUES ({placeholders})", params
            )
            row = conn.execute(
                f"SELECT * FROM {table} WHERE id = ?", (cur.lastrowid,)
            ).fetchone()
            return dict(row)

        return await self._run(_do)

    async def _get_by_id(self, table: str, row_id: int) -> dict[str, Any] | None:
        def _do(conn: sqlite3.Connection) -> dict[str, Any] | None:
            row = conn.execute(
                f"SELECT * FROM {table} WHERE id = ?", (row_id,)
            ).fetchone()
            return _row_to_dict(row)

        return await self._run(_do)

    async def _update_by_id(
        self, table: str, row_id: int, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        if not updates:
            return await self._get_by_id(table, row_id)
        assignments = ", ".join(f"{k} = ?" for k in updates.keys())
        params = (*updates.values(), row_id)

        def _do(conn: sqlite3.Connection) -> dict[str, Any] | None:
            conn.execute(f"UPDATE {table} SET {assignments} WHERE id = ?", params)
            row = conn.execute(
                f"SELECT * FROM {table} WHERE id = ?", (row_id,)
            ).fetchone()
            return _row_to_dict(row)

        return await self._run(_do)

    async def _delete_by_id(self, table: str, row_id: int) -> bool:
        def _do(conn: sqlite3.Connection) -> bool:
            cur = conn.execute(f"DELETE FROM {table} WHERE id = ?", (row_id,))
            return cur.rowcount > 0

        return await self._run(_do)

    # ------------------------------------------------------------------
    # 1. metrics
    # ------------------------------------------------------------------
    async def add_metric(
        self,
        category: str,
        name: str,
        value: float,
        unit: str = "",
        notes: str = "",
    ) -> dict[str, Any]:
        return await self._insert(
            "metrics",
            {
                "category": category,
                "name": name,
                "value": float(value),
                "unit": unit,
                "notes": notes,
                "created_at": _utc_now(),
            },
        )

    async def list_metrics(
        self, category: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if category:
            return await self.execute(
                "SELECT * FROM metrics WHERE category = ? ORDER BY id DESC LIMIT ?",
                (category, limit),
            )
        return await self.execute(
            "SELECT * FROM metrics ORDER BY id DESC LIMIT ?", (limit,)
        )

    async def get_metric(self, metric_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("metrics", metric_id)

    async def delete_metric(self, metric_id: int) -> bool:
        return await self._delete_by_id("metrics", metric_id)

    # ------------------------------------------------------------------
    # 2. open_loops
    # ------------------------------------------------------------------
    async def add_open_loop(
        self,
        source: str,
        title: str,
        sender: str = "",
        summary: str = "",
        priority: str = "P3",
        status: str = "open",
        due_at: str | None = None,
        raw_payload: dict[str, Any] | str = "{}",
    ) -> dict[str, Any]:
        now = _utc_now()
        payload_str = (
            raw_payload
            if isinstance(raw_payload, str)
            else json.dumps(raw_payload, default=str)
        )
        return await self._insert(
            "open_loops",
            {
                "source": source,
                "sender": sender,
                "title": title,
                "summary": summary,
                "priority": priority,
                "status": status,
                "due_at": due_at,
                "raw_payload": payload_str,
                "created_at": now,
                "updated_at": now,
            },
        )

    async def list_open_loops(
        self, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if status:
            return await self.execute(
                "SELECT * FROM open_loops WHERE status = ? ORDER BY priority ASC, id DESC LIMIT ?",
                (status, limit),
            )
        return await self.execute(
            "SELECT * FROM open_loops ORDER BY priority ASC, id DESC LIMIT ?",
            (limit,),
        )

    async def get_open_loop(self, loop_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("open_loops", loop_id)

    async def update_open_loop(
        self, loop_id: int, **fields: Any
    ) -> dict[str, Any] | None:
        allowed = {
            "source",
            "sender",
            "title",
            "summary",
            "priority",
            "status",
            "due_at",
            "raw_payload",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "raw_payload" in updates and not isinstance(updates["raw_payload"], str):
            updates["raw_payload"] = json.dumps(updates["raw_payload"], default=str)
        updates["updated_at"] = _utc_now()
        return await self._update_by_id("open_loops", loop_id, updates)

    async def delete_open_loop(self, loop_id: int) -> bool:
        return await self._delete_by_id("open_loops", loop_id)

    # ------------------------------------------------------------------
    # 3. anomaly_events
    # ------------------------------------------------------------------
    async def add_anomaly_event(
        self,
        camera_id: str | int,
        label: str,
        confidence: float = 0.0,
        summary: str = "",
        image_b64: str = "",
    ) -> dict[str, Any]:
        return await self._insert(
            "anomaly_events",
            {
                "camera_id": str(camera_id),
                "label": label,
                "confidence": float(confidence),
                "summary": summary,
                "image_b64": image_b64,
                "created_at": _utc_now(),
            },
        )

    async def list_anomaly_events(self, limit: int = 100) -> list[dict[str, Any]]:
        return await self.execute(
            "SELECT * FROM anomaly_events ORDER BY id DESC LIMIT ?", (limit,)
        )

    async def get_anomaly_event(self, event_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("anomaly_events", event_id)

    async def delete_anomaly_event(self, event_id: int) -> bool:
        return await self._delete_by_id("anomaly_events", event_id)

    # ------------------------------------------------------------------
    # 4. swarm_jobs
    # ------------------------------------------------------------------
    async def add_swarm_job(
        self,
        task: str,
        branch: str = "",
        worktree_path: str = "",
        status: str = "pending",
        pid: int | None = None,
        last_error: str = "",
    ) -> dict[str, Any]:
        now = _utc_now()
        return await self._insert(
            "swarm_jobs",
            {
                "task": task,
                "branch": branch,
                "worktree_path": worktree_path,
                "status": status,
                "pid": pid,
                "last_error": last_error,
                "created_at": now,
                "updated_at": now,
            },
        )

    async def list_swarm_jobs(
        self, status: str | None = None, limit: int = 100
    ) -> list[dict[str, Any]]:
        if status:
            return await self.execute(
                "SELECT * FROM swarm_jobs WHERE status = ? ORDER BY id DESC LIMIT ?",
                (status, limit),
            )
        return await self.execute(
            "SELECT * FROM swarm_jobs ORDER BY id DESC LIMIT ?", (limit,)
        )

    async def get_swarm_job(self, job_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("swarm_jobs", job_id)

    async def update_swarm_job(
        self, job_id: int, **fields: Any
    ) -> dict[str, Any] | None:
        allowed = {"task", "branch", "worktree_path", "status", "pid", "last_error"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        updates["updated_at"] = _utc_now()
        return await self._update_by_id("swarm_jobs", job_id, updates)

    async def delete_swarm_job(self, job_id: int) -> bool:
        return await self._delete_by_id("swarm_jobs", job_id)

    # ------------------------------------------------------------------
    # 5. clipboard_history
    # ------------------------------------------------------------------
    async def add_clipboard_item(
        self,
        content: str,
        kind: str = "text",
        preview: str = "",
        tags: list[str] | str = "[]",
    ) -> dict[str, Any]:
        tags_str = tags if isinstance(tags, str) else json.dumps(tags)
        return await self._insert(
            "clipboard_history",
            {
                "kind": kind,
                "content": content,
                "preview": preview or content[:160],
                "tags": tags_str,
                "created_at": _utc_now(),
            },
        )

    async def list_clipboard_history(self, limit: int = 50) -> list[dict[str, Any]]:
        return await self.execute(
            "SELECT * FROM clipboard_history ORDER BY id DESC LIMIT ?", (limit,)
        )

    async def get_clipboard_item(self, item_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("clipboard_history", item_id)

    async def delete_clipboard_item(self, item_id: int) -> bool:
        return await self._delete_by_id("clipboard_history", item_id)

    # ------------------------------------------------------------------
    # 6. pulse_rules
    # ------------------------------------------------------------------
    async def add_pulse_rule(
        self,
        name: str,
        kind: str,
        target: str,
        condition: str = "",
        last_value: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        return await self._insert(
            "pulse_rules",
            {
                "name": name,
                "kind": kind,
                "target": target,
                "condition": condition,
                "last_value": last_value,
                "enabled": 1 if enabled else 0,
                "created_at": _utc_now(),
            },
        )

    async def list_pulse_rules(
        self, enabled_only: bool = False
    ) -> list[dict[str, Any]]:
        if enabled_only:
            return await self.execute(
                "SELECT * FROM pulse_rules WHERE enabled = 1 ORDER BY id DESC"
            )
        return await self.execute("SELECT * FROM pulse_rules ORDER BY id DESC")

    async def get_pulse_rule(self, rule_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("pulse_rules", rule_id)

    async def update_pulse_rule(
        self, rule_id: int, **fields: Any
    ) -> dict[str, Any] | None:
        allowed = {"name", "kind", "target", "condition", "last_value", "enabled"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "enabled" in updates:
            updates["enabled"] = 1 if updates["enabled"] else 0
        return await self._update_by_id("pulse_rules", rule_id, updates)

    async def delete_pulse_rule(self, rule_id: int) -> bool:
        return await self._delete_by_id("pulse_rules", rule_id)

    # ------------------------------------------------------------------
    # 7. forged_tools
    # ------------------------------------------------------------------
    async def add_forged_tool(
        self,
        name: str,
        script_path: str,
        description: str = "",
        enabled: bool = True,
    ) -> dict[str, Any]:
        return await self._insert(
            "forged_tools",
            {
                "name": name,
                "description": description,
                "script_path": script_path,
                "enabled": 1 if enabled else 0,
                "created_at": _utc_now(),
            },
        )

    async def list_forged_tools(
        self, enabled_only: bool = False
    ) -> list[dict[str, Any]]:
        if enabled_only:
            return await self.execute(
                "SELECT * FROM forged_tools WHERE enabled = 1 ORDER BY id DESC"
            )
        return await self.execute("SELECT * FROM forged_tools ORDER BY id DESC")

    async def get_forged_tool(self, tool_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("forged_tools", tool_id)

    async def update_forged_tool(
        self, tool_id: int, **fields: Any
    ) -> dict[str, Any] | None:
        allowed = {"name", "description", "script_path", "enabled"}
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "enabled" in updates:
            updates["enabled"] = 1 if updates["enabled"] else 0
        return await self._update_by_id("forged_tools", tool_id, updates)

    async def delete_forged_tool(self, tool_id: int) -> bool:
        return await self._delete_by_id("forged_tools", tool_id)

    # ------------------------------------------------------------------
    # 8. routines
    # ------------------------------------------------------------------
    async def add_routine(
        self,
        title: str,
        cron_or_time: str,
        action_type: str,
        payload: dict[str, Any] | str = "{}",
        enabled: bool = True,
        last_run_at: str | None = None,
    ) -> dict[str, Any]:
        payload_str = (
            payload if isinstance(payload, str) else json.dumps(payload, default=str)
        )
        return await self._insert(
            "routines",
            {
                "title": title,
                "cron_or_time": cron_or_time,
                "action_type": action_type,
                "payload": payload_str,
                "enabled": 1 if enabled else 0,
                "last_run_at": last_run_at,
            },
        )

    async def list_routines(
        self, enabled_only: bool = False
    ) -> list[dict[str, Any]]:
        if enabled_only:
            return await self.execute(
                "SELECT * FROM routines WHERE enabled = 1 ORDER BY id DESC"
            )
        return await self.execute("SELECT * FROM routines ORDER BY id DESC")

    async def get_routine(self, routine_id: int) -> dict[str, Any] | None:
        return await self._get_by_id("routines", routine_id)

    async def update_routine(
        self, routine_id: int, **fields: Any
    ) -> dict[str, Any] | None:
        allowed = {
            "title",
            "cron_or_time",
            "action_type",
            "payload",
            "enabled",
            "last_run_at",
        }
        updates = {k: v for k, v in fields.items() if k in allowed}
        if "payload" in updates and not isinstance(updates["payload"], str):
            updates["payload"] = json.dumps(updates["payload"], default=str)
        if "enabled" in updates:
            updates["enabled"] = 1 if updates["enabled"] else 0
        return await self._update_by_id("routines", routine_id, updates)

    async def delete_routine(self, routine_id: int) -> bool:
        return await self._delete_by_id("routines", routine_id)
