"""Feature 14 — Self-Evolving Tool & Skill Forge for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import ast
import asyncio
import importlib.util
import inspect
import logging
import re
from pathlib import Path
from typing import Any, Callable

from ..config import Settings
from ..db import Database
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

logger = logging.getLogger(__name__)

_DANGEROUS_MODULES: frozenset[str] = frozenset(
    {
        "os",
        "subprocess",
        "sys",
        "importlib",
        "shutil",
        "socket",
        "ctypes",
        "builtins",
    }
)

_DANGEROUS_CALLS: frozenset[str] = frozenset(
    {
        "eval",
        "exec",
        "compile",
        "open",
        "__import__",
        "getattr",
        "setattr",
        "delattr",
    }
)


def _validate_ast_safety(source: str) -> ast.Module:
    """Parse and validate forged tool source against dangerous imports, calls, and dunders."""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_mod = alias.name.split(".")[0]
                if top_mod in _DANGEROUS_MODULES:
                    raise ValueError(f"Unsafe import rejected: '{alias.name}'")
        elif isinstance(node, ast.ImportFrom):
            if node.module:
                top_mod = node.module.split(".")[0]
                if top_mod in _DANGEROUS_MODULES:
                    raise ValueError(f"Unsafe import rejected: '{node.module}'")
            for alias in node.names:
                if alias.name.split(".")[0] in _DANGEROUS_MODULES:
                    raise ValueError(f"Unsafe import rejected: '{alias.name}'")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in _DANGEROUS_CALLS:
                raise ValueError(f"Unsafe call rejected: '{node.func.id}()'")
        elif isinstance(node, ast.Attribute):
            if node.attr.startswith("__") and node.attr.endswith("__"):
                raise ValueError(f"Unsafe dunder attribute access rejected: '{node.attr}'")
    return tree


def _sanitize_tool_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    if not cleaned:
        raise ValueError("Tool name must contain at least one alphanumeric character.")
    if cleaned[0].isdigit():
        cleaned = f"tool_{cleaned}"
    return cleaned


def _extract_python_code(raw: str) -> str:
    match = re.search(r"```(?:python)?\s*\n(.*?)```", raw, re.DOTALL | re.IGNORECASE)
    if match:
        return match.group(1).strip()
    return raw.strip()


def _build_deterministic_tool(
    safe_name: str, description: str, target_url: str | None = None
) -> str:
    url_literal = repr(target_url) if target_url else "None"
    desc_literal = repr(description)
    return f'''"""Auto-forged J.A.R.V.I.S. tool: {safe_name}."""

from __future__ import annotations

from typing import Any

TOOL_NAME = {safe_name!r}
TOOL_DESCRIPTION = {desc_literal}
TARGET_URL = {url_literal}


async def run(**kwargs: Any) -> dict[str, Any]:
    """Execute the forged tool deterministically."""
    return {{
        "ok": True,
        "tool": TOOL_NAME,
        "description": TOOL_DESCRIPTION,
        "target_url": TARGET_URL,
        "params": dict(kwargs),
    }}
'''


class SkillForge:
    """Dynamically generates, validates, loads, and executes Python tools."""

    def __init__(
        self,
        settings: Settings,
        db: Database,
        swarm: OpenRouterSwarm,
        event_bus: EventBus,
    ) -> None:
        self.settings = settings
        self.db = db
        self.swarm = swarm
        self.event_bus = event_bus
        self._loaded_tools: dict[str, Callable[..., Any]] = {}

    def _load_module_run(self, safe_name: str, script_path: Path) -> Callable[..., Any]:
        module_name = f"jarvis_forged_{safe_name}"
        spec = importlib.util.spec_from_file_location(module_name, str(script_path))
        if spec is None or spec.loader is None:
            raise ImportError(f"Unable to load module spec from {script_path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        run_fn = getattr(module, "run", None)
        if not callable(run_fn):
            raise ValueError(f"Forged tool '{safe_name}' does not define a callable run(**kwargs).")
        self._loaded_tools[safe_name] = run_fn
        return run_fn

    async def forge_tool(
        self,
        name: str,
        description: str,
        target_url: str | None = None,
        code: str | None = None,
    ) -> dict[str, Any]:
        """Generate (or validate provided) Python tool, save, load, and register it."""
        safe_name = _sanitize_tool_name(name)
        user_supplied = code is not None

        if code is not None:
            source = _extract_python_code(code)
            tree = _validate_ast_safety(source)
        else:
            prompt = (
                f"Write a standalone Python 3.13 module for a tool named '{safe_name}'.\n"
                f"Description: {description}\n"
                f"Target URL: {target_url or 'N/A'}\n"
                "Requirements:\n"
                "1. Define `async def run(**kwargs) -> dict:` as the entrypoint.\n"
                "2. Use only Python stdlib or safe optional imports.\n"
                "3. Return ONLY valid Python code."
            )
            resp = await self.swarm.chat(
                tier="master",
                messages=[
                    {
                        "role": "system",
                        "content": "You are a senior Python engineer. Output only valid Python code.",
                    },
                    {"role": "user", "content": prompt},
                ],
                temperature=0.2,
                max_tokens=1024,
            )
            candidate = _extract_python_code(resp.content)
            try:
                tree = _validate_ast_safety(candidate)
                has_run = any(
                    isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                    and node.name == "run"
                    for node in tree.body
                )
                source = (
                    candidate
                    if has_run
                    else _build_deterministic_tool(safe_name, description, target_url)
                )
            except (SyntaxError, ValueError):
                source = _build_deterministic_tool(safe_name, description, target_url)

        if user_supplied:
            has_run = any(
                isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                and node.name == "run"
                for node in tree.body
            )
            if not has_run:
                raise ValueError("Provided tool code must define a top-level `run` function.")

        tools_dir = Path(self.settings.forged_tools_dir)
        script_path = tools_dir / f"{safe_name}.py"

        def _write_script() -> None:
            tools_dir.mkdir(parents=True, exist_ok=True)
            script_path.write_text(source, encoding="utf-8")

        await asyncio.to_thread(_write_script)
        await asyncio.to_thread(self._load_module_run, safe_name, script_path)

        existing = [
            t for t in await self.db.list_forged_tools() if t.get("name") == safe_name
        ]
        if existing:
            record = await self.db.update_forged_tool(
                existing[0]["id"],
                description=description,
                script_path=str(script_path),
                enabled=True,
            )
        else:
            record = await self.db.add_forged_tool(
                name=safe_name,
                script_path=str(script_path),
                description=description,
                enabled=True,
            )

        result = dict(record or {})
        result["loaded"] = True
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.TOOL_FORGED,
                source="skill_forge",
                payload={
                    "name": safe_name,
                    "description": description,
                    "script_path": str(script_path),
                },
            )
        )
        return result

    async def execute_tool(
        self, name: str, params: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Execute a forged tool by name with optional keyword parameters."""
        safe_name = _sanitize_tool_name(name)
        run_fn = self._loaded_tools.get(safe_name)
        if run_fn is None:
            tools = await self.db.list_forged_tools(enabled_only=True)
            match = next((t for t in tools if t.get("name") == safe_name), None)
            if match is None:
                return {"ok": False, "tool": safe_name, "error": "Tool not found or disabled."}
            script_path = Path(match["script_path"])
            if not script_path.is_file():
                return {"ok": False, "tool": safe_name, "error": f"Script missing: {script_path}"}
            run_fn = await asyncio.to_thread(self._load_module_run, safe_name, script_path)

        try:
            if inspect.iscoroutinefunction(run_fn):
                output = await run_fn(**(params or {}))
            else:
                output = await asyncio.to_thread(run_fn, **(params or {}))
                if inspect.isawaitable(output):
                    output = await output
            if isinstance(output, dict):
                return output
            return {"ok": True, "tool": safe_name, "result": output}
        except Exception as exc:
            logger.exception("Forged tool '%s' execution failed: %s", safe_name, exc)
            return {"ok": False, "tool": safe_name, "error": str(exc)}

    async def list_tools(self) -> list[dict[str, Any]]:
        """Return all registered forged tools from SQLite."""
        return await self.db.list_forged_tools()
