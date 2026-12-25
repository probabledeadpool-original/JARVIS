"""Episodic & semantic memory layer with Mem0 integration and SQLite fallback."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any

from .config import get_settings
from .db import Database

logger = logging.getLogger(__name__)

_MEMORY_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS jarvis_memory (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL,
    text TEXT NOT NULL,
    metadata TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jarvis_memory_user
    ON jarvis_memory(user_id, created_at DESC);
"""


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


class MemoryLayer:
    """Wraps Mem0 (Cloud or local) with automatic SQLite episodic fallback."""

    def __init__(
        self,
        db: Database | None = None,
        mem0_api_key: str | None = None,
        prefer_local_mem0: bool = False,
    ) -> None:
        settings = get_settings()
        self._db = db or Database(settings.db_path)
        self._api_key = (
            mem0_api_key if mem0_api_key is not None else settings.mem0_api_key
        )
        self._prefer_local_mem0 = prefer_local_mem0
        self._mem0_client: Any = None
        self._mem0_mode: str = "sqlite"
        self._schema_ready = False
        self._init_mem0()

    def _init_mem0(self) -> None:
        if self._api_key:
            try:
                from mem0 import MemoryClient  # type: ignore[import-not-found]

                self._mem0_client = MemoryClient(api_key=self._api_key)
                self._mem0_mode = "mem0_cloud"
                return
            except Exception as exc:
                logger.info("Mem0 cloud unavailable, falling back: %s", exc)

        if self._prefer_local_mem0:
            try:
                from mem0 import Memory  # type: ignore[import-not-found]

                self._mem0_client = Memory()
                self._mem0_mode = "mem0_local"
                return
            except Exception as exc:
                logger.info("Mem0 local unavailable, using SQLite fallback: %s", exc)

        self._mem0_client = None
        self._mem0_mode = "sqlite"

    @property
    def backend_mode(self) -> str:
        """Active storage backend ('mem0_cloud', 'mem0_local', or 'sqlite')."""
        return self._mem0_mode

    async def _ensure_table(self) -> None:
        if self._schema_ready:
            return
        await self._db.init()
        await self._db._run(lambda conn: conn.executescript(_MEMORY_TABLE_SQL))
        self._schema_ready = True

    async def add_memory(
        self,
        text: str,
        user_id: str = "default",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Store an episodic memory in Mem0 (if configured) and/or SQLite fallback."""
        meta = metadata or {}
        mem0_raw: Any = None
        backend_used = "sqlite"
        if self._mem0_client is not None:
            try:
                mem0_raw = await asyncio.to_thread(
                    self._mem0_client.add,
                    text,
                    user_id=user_id,
                    metadata=meta,
                )
                backend_used = self._mem0_mode
            except Exception as exc:
                logger.warning("Mem0 add failed, falling back to SQLite: %s", exc)

        await self._ensure_table()
        mem_id = uuid.uuid4().hex
        now = datetime.now(timezone.utc).isoformat()
        meta_json = json.dumps(meta, default=str)
        await self._db.execute(
            "INSERT INTO jarvis_memory (id, user_id, text, metadata, created_at) VALUES (?, ?, ?, ?, ?)",
            (mem_id, user_id, text, meta_json, now),
        )
        out: dict[str, Any] = {
            "id": mem_id,
            "backend": backend_used,
            "user_id": user_id,
            "text": text,
            "metadata": meta,
            "created_at": now,
        }
        if mem0_raw is not None:
            out["raw"] = mem0_raw
        return out

    async def search_memory(
        self,
        query: str,
        user_id: str = "default",
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        """Search memories by semantic similarity (Mem0) or token-overlap fallback."""
        if self._mem0_client is not None:
            try:
                raw = await asyncio.to_thread(
                    self._mem0_client.search,
                    query,
                    user_id=user_id,
                    limit=limit,
                )
                results = raw.get("results", raw) if isinstance(raw, dict) else raw
                if isinstance(results, list):
                    return [
                        {
                            "id": item.get("id", ""),
                            "text": item.get("memory", item.get("text", "")),
                            "score": item.get("score", 1.0),
                            "metadata": item.get("metadata", {}),
                            "backend": self._mem0_mode,
                        }
                        for item in results[:limit]
                    ]
            except Exception as exc:
                logger.warning("Mem0 search failed, falling back to SQLite: %s", exc)

        await self._ensure_table()
        rows = await self._db.execute(
            "SELECT id, user_id, text, metadata, created_at FROM jarvis_memory WHERE user_id = ? ORDER BY created_at DESC LIMIT 500",
            (user_id,),
        )
        q_tokens = _tokenize(query)
        q_lower = query.strip().lower()
        scored: list[tuple[float, dict[str, Any]]] = []
        for row in rows:
            text_val = row["text"]
            t_tokens = _tokenize(text_val)
            overlap = len(q_tokens & t_tokens)
            substring_bonus = 1.5 if q_lower and q_lower in text_val.lower() else 0.0
            score = (
                (overlap / max(len(q_tokens), 1)) + substring_bonus
                if q_tokens
                else 0.0
            )
            if not q_tokens or score > 0:
                try:
                    parsed_meta = json.loads(row["metadata"])
                except Exception:
                    parsed_meta = {}
                scored.append(
                    (
                        score,
                        {
                            "id": row["id"],
                            "user_id": row["user_id"],
                            "text": text_val,
                            "score": round(score, 4),
                            "metadata": parsed_meta,
                            "created_at": row["created_at"],
                            "backend": "sqlite",
                        },
                    )
                )
        scored.sort(key=lambda pair: pair[0], reverse=True)
        return [item for _, item in scored[:limit]]

    async def list_memories(
        self, user_id: str = "default", limit: int = 50
    ) -> list[dict[str, Any]]:
        """List recent episodic memories from SQLite fallback store."""
        await self._ensure_table()
        rows = await self._db.execute(
            "SELECT id, user_id, text, metadata, created_at FROM jarvis_memory WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
            (user_id, limit),
        )
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                parsed_meta = json.loads(row["metadata"])
            except Exception:
                parsed_meta = {}
            out.append(
                {
                    "id": row["id"],
                    "user_id": row["user_id"],
                    "text": row["text"],
                    "metadata": parsed_meta,
                    "created_at": row["created_at"],
                    "backend": "sqlite",
                }
            )
        return out
