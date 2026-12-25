"""Feature 21 — Real-Time Market / Feed Pulse Watcher."""

from __future__ import annotations

import inspect
import logging
import operator
import re
from typing import Any, Callable

from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

logger = logging.getLogger(__name__)

_NUM_COND_RE = re.compile(r"^\s*(>=|<=|!=|==|>|<)\s*(-?\d+(?:\.\d+)?)\s*$")
_OPS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}


class PulseWatcher:
    """Monitors threshold, substring, and semantic rules across feeds/markets."""

    def __init__(
        self,
        db: Database,
        swarm: OpenRouterSwarm,
        event_bus: EventBus,
        focus_guardian: Any | None = None,
        fetcher: Callable[..., Any] | None = None,
        fetch_target_value: Callable[..., Any] | None = None,
    ) -> None:
        self.db = db
        self.swarm = swarm
        self.event_bus = event_bus
        self.focus_guardian = focus_guardian
        self.fetcher = fetcher or fetch_target_value

    async def add_rule(
        self, name: str, kind: str, target: str, condition: str
    ) -> dict[str, Any]:
        """Register a new pulse watch rule in SQLite."""
        return await self.db.add_pulse_rule(
            name=name,
            kind=kind,
            target=target,
            condition=condition,
            enabled=True,
        )

    async def _check_condition(self, condition: str, current_value: str) -> bool:
        cond = condition.strip()
        if not cond:
            return False

        num_match = _NUM_COND_RE.match(cond)
        if num_match:
            op_str, threshold_str = num_match.groups()
            try:
                val = float(str(current_value).strip())
                threshold = float(threshold_str)
                return _OPS[op_str](val, threshold)
            except ValueError:
                return False

        if cond.lower().startswith("contains:"):
            needle = cond.split(":", 1)[1].strip().lower()
            return bool(needle) and needle in str(current_value).lower()

        resp = await self.swarm.chat(
            tier="triage",
            messages=[
                {
                    "role": "system",
                    "content": "Answer ONLY 'YES' or 'NO' whether the condition is satisfied.",
                },
                {
                    "role": "user",
                    "content": f"Condition: {cond}\nCurrent value: {current_value}",
                },
            ],
            temperature=0.0,
            max_tokens=16,
        )
        return "yes" in resp.content.strip().lower()

    async def evaluate_rule(
        self, rule_id: int, current_value: str
    ) -> dict[str, Any]:
        """Evaluate a pulse rule against current_value and emit PULSE_TRIGGERED if met."""
        rule = await self.db.get_pulse_rule(rule_id)
        if rule is None:
            raise ValueError(f"Pulse rule {rule_id} not found.")

        triggered = await self._check_condition(rule.get("condition", ""), current_value)
        await self.db.update_pulse_rule(rule_id, last_value=str(current_value))

        brief = ""
        if triggered:
            resp = await self.swarm.chat(
                tier="voice_fast",
                messages=[
                    {
                        "role": "system",
                        "content": "Write exactly ONE crisp sentence summarizing this triggered alert.",
                    },
                    {
                        "role": "user",
                        "content": (
                            f"Rule: {rule['name']} ({rule['kind']} on {rule['target']}), "
                            f"condition '{rule['condition']}' matched value '{current_value}'."
                        ),
                    },
                ],
                temperature=0.2,
                max_tokens=96,
            )
            brief = resp.content.strip()
            alert_payload = {
                "rule_id": rule_id,
                "name": rule["name"],
                "kind": rule["kind"],
                "target": rule["target"],
                "condition": rule["condition"],
                "current_value": str(current_value),
                "brief": brief,
            }
            if self.focus_guardian is None or self.focus_guardian.filter_alert(
                "P2", alert_payload
            ):
                await self.event_bus.publish(
                    JarvisEvent(
                        type=EventType.PULSE_TRIGGERED,
                        source="pulse_watcher",
                        payload=alert_payload,
                    )
                )

        return {
            "rule_id": rule_id,
            "name": rule["name"],
            "triggered": triggered,
            "current_value": str(current_value),
            "brief": brief,
        }

    async def fetch_target_value(
        self,
        rule: dict[str, Any],
        fetcher: Callable[..., Any] | None = None,
    ) -> str | None:
        """Fetch live target value for a pulse rule using the configured fetcher callback."""
        cb = fetcher or self.fetcher
        if cb is None:
            return None

        try:
            params = inspect.signature(cb).parameters
            positional = [
                p
                for p in params.values()
                if p.kind
                in (
                    inspect.Parameter.POSITIONAL_ONLY,
                    inspect.Parameter.POSITIONAL_OR_KEYWORD,
                )
            ]
            use_two_args = len(positional) == 2
        except (TypeError, ValueError):
            use_two_args = False

        res = (
            cb(rule.get("kind", ""), rule.get("target", ""))
            if use_two_args
            else cb(rule)
        )
        if inspect.isawaitable(res):
            res = await res
        return None if res is None else str(res)

    async def poll_all_rules(
        self, fetcher: Callable[..., Any] | None = None
    ) -> list[dict[str, Any]]:
        """Poll all enabled pulse rules against live APIs via the fetcher callback."""
        rules = await self.db.list_pulse_rules(enabled_only=True)
        results: list[dict[str, Any]] = []
        for rule in rules:
            try:
                value = await self.fetch_target_value(rule, fetcher=fetcher)
                if value is None:
                    continue
                results.append(await self.evaluate_rule(int(rule["id"]), value))
            except Exception as exc:
                logger.warning(
                    "PulseWatcher failed polling rule %s (%s): %s",
                    rule.get("id"),
                    rule.get("name"),
                    exc,
                )
                results.append(
                    {
                        "rule_id": rule.get("id"),
                        "name": rule.get("name", ""),
                        "triggered": False,
                        "error": str(exc),
                    }
                )
        return results
