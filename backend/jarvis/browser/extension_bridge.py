"""Chrome Unread Message Harvester & Background Triage Engine for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import json
import logging
import re
import uuid
from typing import Any

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm
from ..memory import MemoryLayer

logger = logging.getLogger(__name__)

_OTP_RE = re.compile(
    r"\b(otp|one[- ]time\s*(?:password|passcode|code)|verification\s*code|2fa\s*code|"
    r"security\s*code|login\s*code|auth(?:entication)?\s*code)\b",
    re.IGNORECASE,
)
_OTP_DIGITS_RE = re.compile(r"\b\d{4,8}\b")
_NEWSLETTER_SENDER_RE = re.compile(
    r"(no[-_.]?reply|noreply|newsletter|digest|marketing|promo|notifications?@|"
    r"updates?@|mailer-daemon|donotreply)",
    re.IGNORECASE,
)
_NEWSLETTER_TEXT_RE = re.compile(
    r"(unsubscribe|view\s+in\s+(?:your\s+)?browser|manage\s+(?:your\s+)?preferences|"
    r"opt[- ]out\s+of\s+(?:these\s+)?emails|you\s+are\s+receiving\s+this\s+email\s+because)",
    re.IGNORECASE,
)
_SPAM_RE = re.compile(
    r"(congratulations[,! ]+you\s+(?:have\s+)?won|claim\s+your\s+prize|"
    r"crypto\s+airdrop|act\s+now\s+limited\s+time|wire\s+transfer\s+urgent)",
    re.IGNORECASE,
)
_P1_HINT_RE = re.compile(
    r"\b(urgent|asap|immediately|emergency|production\s+down|outage|sev[- ]?1|"
    r"p1|deadline\s+today|due\s+today|due\s+in\s+\d+\s*(?:min|hour))\b",
    re.IGNORECASE,
)
_P2_HINT_RE = re.compile(
    r"\b(tomorrow|deadline|submit|review\s+needed|waiting\s+on\s+you|please\s+reply|"
    r"follow\s+up|action\s+required|meeting|interview)\b",
    re.IGNORECASE,
)
_VALID_PRIORITIES = {"P1", "P2", "P3", "P4", "P5"}


def _is_noise_message(source: str, sender: str, subject: str, text: str) -> str | None:
    """Return a noise reason ('otp', 'newsletter', 'spam', 'empty') or None if actionable."""
    combined = f"{subject}\n{text}".strip()
    if not combined:
        return "empty"
    if _OTP_RE.search(combined) and _OTP_DIGITS_RE.search(combined):
        return "otp"
    if _SPAM_RE.search(combined):
        return "spam"
    if _NEWSLETTER_SENDER_RE.search(sender) or _NEWSLETTER_TEXT_RE.search(combined):
        # Allow direct security/account alerts unless clearly promotional
        if "unsubscribe" in combined.lower() or _NEWSLETTER_SENDER_RE.search(sender):
            return "newsletter"
    return None


def _parse_triage_json(content: str) -> dict[str, Any]:
    raw = content.strip()
    if raw.startswith("```"):
        raw = "\n".join(
            line for line in raw.splitlines() if not line.strip().startswith("```")
        ).strip()
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start != -1 and end > start:
            try:
                parsed = json.loads(raw[start : end + 1])
                if isinstance(parsed, dict):
                    return parsed
            except json.JSONDecodeError:
                pass
    return {}


def _heuristic_priority(text: str) -> str:
    if _P1_HINT_RE.search(text):
        return "P1"
    if _P2_HINT_RE.search(text):
        return "P2"
    return "P3"


def _normalize_messages(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Normalize single or batched extension payloads into a uniform message list."""
    default_source = str(payload.get("source") or payload.get("platform") or "extension")
    raw_items = payload.get("messages") or payload.get("items")
    if isinstance(raw_items, list):
        items = [m for m in raw_items if isinstance(m, dict)]
    elif any(k in payload for k in ("text", "body", "subject", "snippet", "message")):
        items = [payload]
    else:
        items = []

    normalized: list[dict[str, Any]] = []
    for item in items:
        text = str(
            item.get("text")
            or item.get("body")
            or item.get("message")
            or item.get("snippet")
            or ""
        ).strip()
        subject = str(item.get("subject") or item.get("title") or "").strip()
        sender = str(
            item.get("sender") or item.get("author") or item.get("from") or ""
        ).strip()
        source = str(item.get("source") or item.get("platform") or default_source).lower()
        normalized.append(
            {
                "source": source,
                "sender": sender,
                "subject": subject,
                "text": text,
                "url": str(item.get("url") or payload.get("url") or ""),
                "timestamp": str(item.get("timestamp") or ""),
                "raw": item,
            }
        )
    return normalized


class TriageEngine:
    """Filters incoming extension messages, extracts open loops, and builds wake-up briefings."""

    def __init__(
        self,
        db: Database | None = None,
        swarm: OpenRouterSwarm | None = None,
        event_bus: EventBus | None = None,
        memory: MemoryLayer | None = None,
        focus_guardian: Any | None = None,
    ) -> None:
        self.db = db or Database()
        self.swarm = swarm or OpenRouterSwarm()
        self.event_bus = event_bus or EventBus()
        self.memory = memory or MemoryLayer(db=self.db)
        self.focus_guardian = focus_guardian

    async def ingest_extension_messages(
        self, payload: dict[str, Any]
    ) -> list[dict[str, Any]]:
        """Filter noise, triage unread messages via LLM, store open loops, and emit events."""
        await self.db.init()
        messages = _normalize_messages(payload)
        created_loops: list[dict[str, Any]] = []

        for msg in messages:
            noise_reason = _is_noise_message(
                msg["source"], msg["sender"], msg["subject"], msg["text"]
            )
            if noise_reason is not None:
                logger.debug(
                    "Filtered %s message from %s (%s)",
                    msg["source"],
                    msg["sender"],
                    noise_reason,
                )
                continue

            combined_text = (
                f"Subject: {msg['subject']}\n{msg['text']}"
                if msg["subject"]
                else msg["text"]
            )
            triage_prompt = (
                "Triage this unread message for an executive assistant.\n"
                f"Source: {msg['source']}\n"
                f"Sender: {msg['sender'] or 'unknown'}\n"
                f"Content:\n{combined_text[:1500]}\n\n"
                "Return strict JSON:\n"
                '{"ignore": false, "title": "short action title", '
                '"summary": "1-2 sentence summary of reply/commitment/deadline", '
                '"priority": "P1|P2|P3|P4|P5", "due_at": null}'
            )
            resp = await self.swarm.chat(
                tier="triage",
                messages=[
                    {
                        "role": "system",
                        "content": (
                            "Filter OTPs, spam, and newsletters (set ignore=true). "
                            "For real messages, extract pending replies, commitments, or deadlines."
                        ),
                    },
                    {"role": "user", "content": triage_prompt},
                ],
                json_mode=True,
            )

            parsed = _parse_triage_json(resp.content)
            is_local_fallback = resp.fallback or parsed.get("status") == "local_fallback"

            if not is_local_fallback and parsed.get("ignore") is True:
                continue

            if is_local_fallback:
                title_base = msg["subject"] or msg["text"].splitlines()[0]
                title = title_base[:90] or f"Message from {msg['sender'] or msg['source']}"
                summary = msg["text"][:240]
                priority = _heuristic_priority(combined_text)
                due_at = None
            else:
                raw_prio = str(parsed.get("priority", "P3")).upper()
                priority = raw_prio if raw_prio in _VALID_PRIORITIES else _heuristic_priority(combined_text)
                title = str(
                    parsed.get("title")
                    or msg["subject"]
                    or f"Reply to {msg['sender'] or msg['source']}"
                )[:120]
                summary = str(parsed.get("summary") or msg["text"][:240])
                due_val = parsed.get("due_at")
                due_at = str(due_val) if due_val else None

            loop_row = await self.db.add_open_loop(
                source=msg["source"],
                title=title,
                sender=msg["sender"],
                summary=summary,
                priority=priority,
                status="open",
                due_at=due_at,
                raw_payload=msg["raw"],
            )
            created_loops.append(loop_row)

            if self.focus_guardian is None or self.focus_guardian.filter_alert(
                priority,
                {"open_loop": loop_row, "source": "triage_engine"},
            ):
                await self.event_bus.publish(
                    JarvisEvent(
                        type=EventType.OPEN_LOOP_CREATED,
                        source="triage_engine",
                        payload={
                            "open_loop": loop_row,
                            "priority": priority,
                            "interrupt": priority == "P1",
                            "loud": priority == "P1",
                        },
                    )
                )

        return created_loops

    async def generate_wakeup_briefing(self, limit: int = 10) -> dict[str, Any]:
        """Generate a 10-second wake-up summary combining open loops and Mem0 context."""
        await self.db.init()
        open_loops = await self.db.list_open_loops(status="open", limit=limit)
        memory_context = await self.memory.search_memory(
            "pending commitments deadlines urgent messages", limit=5
        )

        p1_count = sum(1 for item in open_loops if item.get("priority") == "P1")
        p2_count = sum(1 for item in open_loops if item.get("priority") == "P2")

        if not open_loops and not memory_context:
            return {
                "briefing": "All clear. You have zero open loops and no pending urgent items.",
                "open_loop_count": 0,
                "p1_count": 0,
                "p2_count": 0,
                "open_loops": [],
                "memory_context": [],
            }

        loop_lines = [
            f"- [{item.get('priority', 'P3')}] ({item.get('source', '')}) "
            f"{item.get('title', '')} — {item.get('sender', 'unknown')}"
            for item in open_loops[:limit]
        ]
        mem_lines = [f"- {m.get('text', '')}" for m in memory_context[:5] if m.get("text")]

        prompt = (
            "Deliver a crisp 10-second spoken wake-up briefing (max 3-4 sentences).\n"
            f"Open loops ({len(open_loops)}):\n"
            + ("\n".join(loop_lines) or "None")
            + "\nRecent memory context:\n"
            + ("\n".join(mem_lines) or "None")
        )
        resp = await self.swarm.chat(
            tier="voice_fast",
            messages=[
                {
                    "role": "system",
                    "content": "You are J.A.R.V.I.S. Be concise, calm, and prioritize P1/P2 items first.",
                },
                {"role": "user", "content": prompt},
            ],
            max_tokens=220,
        )

        if resp.fallback:
            top_titles = "; ".join(
                f"{item.get('priority')}: {item.get('title')}"
                for item in open_loops[:3]
            )
            briefing_text = (
                f"You have {len(open_loops)} open loops "
                f"({p1_count} P1, {p2_count} P2). "
                + (f"Top items: {top_titles}." if top_titles else "")
            ).strip()
        else:
            briefing_text = resp.content.strip()

        return {
            "briefing": briefing_text,
            "open_loop_count": len(open_loops),
            "p1_count": p1_count,
            "p2_count": p2_count,
            "open_loops": open_loops,
            "memory_context": memory_context,
        }


class ChromeExtensionBridge:
    """Bidirectional RPC bridge for sending commands to the Chrome extension over /ws/extension."""

    def __init__(self) -> None:
        self.pending_commands: dict[str, asyncio.Future[dict[str, Any]]] = {}

    async def send_command(
        self,
        connection_manager: Any,
        action: str,
        params: dict[str, Any] | None = None,
        timeout: float = 10.0,
    ) -> dict[str, Any]:
        """Dispatch a command to connected Chrome extension clients and await its result."""
        if connection_manager is None or connection_manager.connection_count("extension") == 0:
            return {
                "ok": False,
                "action": action,
                "error": "No Chrome extension connected on /ws/extension.",
            }

        cmd_id = uuid.uuid4().hex
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict[str, Any]] = loop.create_future()
        self.pending_commands[cmd_id] = future

        payload = {
            "type": "command",
            "id": cmd_id,
            "action": action,
            "params": params or {},
        }
        try:
            await connection_manager.broadcast("extension", payload)
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            return {
                "ok": False,
                "id": cmd_id,
                "action": action,
                "error": f"Extension command '{action}' timed out after {timeout}s.",
            }
        finally:
            self.pending_commands.pop(cmd_id, None)

    def resolve_command(self, payload: dict[str, Any]) -> bool:
        """Resolve a pending command future from an incoming `command_result` message."""
        if not isinstance(payload, dict) or payload.get("type") != "command_result":
            return False

        cmd_id = str(payload.get("id") or "")
        future = self.pending_commands.pop(cmd_id, None)
        if future is None or future.done():
            return False

        result_payload = {
            "ok": bool(payload.get("ok", False)),
            "id": cmd_id,
            "result": payload.get("result"),
            "error": payload.get("error"),
        }
        future.set_result(result_payload)
        return True
