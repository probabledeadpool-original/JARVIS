"""Feature 12: Adversarial Critic-Fixer Loop for staged diffs."""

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

_SEVERITY_RANK = {
    "none": 0,
    "low": 1,
    "medium": 2,
    "high": 3,
    "critical": 4,
}

_DETERMINISTIC_RULES: list[tuple[str, str, re.Pattern[str], str]] = [
    (
        "critical",
        "exposed_aws_key",
        re.compile(r"AKIA[0-9A-Z]{16}"),
        "Remove hardcoded AWS Access Key ID and load from environment variables.",
    ),
    (
        "critical",
        "exposed_private_key",
        re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH )?PRIVATE KEY-----"),
        "Remove private key material from repository and store in a secrets manager.",
    ),
    (
        "critical",
        "exposed_token",
        re.compile(r"\b(?:sk-[A-Za-z0-9]{16,}|ghp_[A-Za-z0-9]{20,}|xox[baprs]-[A-Za-z0-9-]{10,})\b"),
        "Revoke the exposed token immediately and inject it via environment config.",
    ),
    (
        "high",
        "exposed_api_key",
        re.compile(
            r"(?:api[_-]?key|secret[_-]?key|auth[_-]?token|access[_-]?token)\s*[:=]\s*['\"][A-Za-z0-9_\-]{12,}['\"]",
            re.IGNORECASE,
        ),
        "Replace hardcoded API key/token literal with an environment variable lookup.",
    ),
    (
        "high",
        "hardcoded_password",
        re.compile(
            r"\bpassword\s*[:=]\s*['\"][^'\"]{4,}['\"]",
            re.IGNORECASE,
        ),
        "Avoid hardcoded passwords; read credentials from secure runtime config.",
    ),
    (
        "high",
        "dangerous_eval",
        re.compile(r"\b(?:eval|exec)\s*\("),
        "Replace eval/exec with safe parsing (e.g., ast.literal_eval or json.loads).",
    ),
    (
        "high",
        "subprocess_shell_true",
        re.compile(r"shell\s*=\s*True"),
        "Pass argument lists with shell=False to prevent command injection.",
    ),
    (
        "medium",
        "unsafe_pickle",
        re.compile(r"\bpickle\.loads?\s*\("),
        "Avoid deserializing untrusted data with pickle; prefer JSON.",
    ),
]


def _git_cached_diff(repo_root: Path) -> str:
    res = subprocess.run(
        ["git", "diff", "--cached"],
        cwd=str(repo_root),
        capture_output=True,
        text=True,
        check=False,
    )
    return res.stdout if res.returncode == 0 else ""


def _max_severity(a: str, b: str) -> str:
    ra = _SEVERITY_RANK.get(a.lower(), 0)
    rb = _SEVERITY_RANK.get(b.lower(), 0)
    return a.lower() if ra >= rb else b.lower()


def _scan_diff_deterministic(diff_text: str) -> tuple[list[dict[str, Any]], list[str], str]:
    findings: list[dict[str, Any]] = []
    patches: list[str] = []
    max_sev = "none"

    for lineno, line in enumerate(diff_text.splitlines(), start=1):
        if not line.startswith("+") or line.startswith("+++"):
            continue
        added = line[1:]
        for sev, rule_id, pattern, suggestion in _DETERMINISTIC_RULES:
            if pattern.search(added):
                max_sev = _max_severity(max_sev, sev)
                findings.append(
                    {
                        "rule": rule_id,
                        "severity": sev,
                        "line": lineno,
                        "snippet": added.strip()[:160],
                        "source": "deterministic",
                    }
                )
                if suggestion not in patches:
                    patches.append(suggestion)

    return findings, patches, max_sev


class AdversarialCritic:
    """Performs deterministic + LLM security and race-condition review on staged diffs."""

    def __init__(self, swarm: OpenRouterSwarm, event_bus: EventBus) -> None:
        self.swarm = swarm
        self.event_bus = event_bus

    async def audit_staged_diff(
        self,
        repo_root: Path | None = None,
        diff_text: str | None = None,
    ) -> dict[str, Any]:
        """Audit staged git diff for secrets, dangerous calls, auth, and race conditions."""
        root = Path(repo_root) if repo_root is not None else REPO_ROOT
        diff = (
            diff_text
            if diff_text is not None
            else await asyncio.to_thread(_git_cached_diff, root)
        )

        if not diff.strip():
            return {
                "severity": "none",
                "findings": [],
                "auto_patch_suggestions": [],
                "escalate_voice": False,
                "diff_bytes": 0,
            }

        det_findings, det_patches, det_sev = _scan_diff_deterministic(diff)

        prompt = (
            "Review this staged git diff for security vulnerabilities, auth bypasses, "
            "race conditions, and exposed secrets. Return JSON with keys: "
            "severity (none|low|medium|high|critical), findings (list), "
            "auto_patch_suggestions (list).\n\n"
            f"```diff\n{diff[:12000]}\n```"
        )
        resp = await self.swarm.chat(
            tier="master",
            messages=[
                {
                    "role": "system",
                    "content": "You are an adversarial security code reviewer. Respond in JSON.",
                },
                {"role": "user", "content": prompt},
            ],
            json_mode=True,
        )

        llm_sev = "none"
        llm_findings: list[Any] = []
        llm_patches: list[str] = []
        try:
            parsed = json.loads(resp.content)
            if isinstance(parsed, dict):
                cand_sev = str(parsed.get("severity", "none")).lower()
                if cand_sev in _SEVERITY_RANK:
                    llm_sev = cand_sev
                if isinstance(parsed.get("findings"), list):
                    llm_findings = parsed["findings"]
                if isinstance(parsed.get("auto_patch_suggestions"), list):
                    llm_patches = [str(p) for p in parsed["auto_patch_suggestions"]]
        except json.JSONDecodeError:
            pass

        severity = _max_severity(det_sev, llm_sev)
        findings = det_findings + llm_findings
        auto_patch_suggestions = det_patches + [
            p for p in llm_patches if p not in det_patches
        ]
        escalate_voice = severity in {"high", "critical"}

        if escalate_voice:
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.ERROR,
                    source="adversarial_critic",
                    payload={
                        "severity": severity,
                        "finding_count": len(findings),
                        "escalate_voice": True,
                    },
                )
            )

        return {
            "severity": severity,
            "findings": findings,
            "auto_patch_suggestions": auto_patch_suggestions,
            "escalate_voice": escalate_voice,
            "diff_bytes": len(diff.encode("utf-8")),
            "model": resp.model,
            "fallback": resp.fallback,
        }
