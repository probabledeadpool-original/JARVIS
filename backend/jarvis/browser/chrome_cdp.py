"""Live Chrome Takeover via Chrome DevTools Protocol (CDP) for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx

from ..config import Settings, get_settings, validate_url
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

logger = logging.getLogger(__name__)


def _cdp_unavailable_result(cdp_url: str, goal: str = "") -> dict[str, Any]:
    """Return a clear, actionable status payload when Chrome CDP is unreachable."""
    msg = (
        f"Chrome CDP is not reachable at {cdp_url}. "
        "Launch Chrome with --remote-debugging-port=9222 (e.g., "
        "`chrome.exe --remote-debugging-port=9222`) and ensure you are logged in."
    )
    return {
        "status": "cdp_unavailable",
        "goal": goal,
        "cdp_url": cdp_url,
        "steps": [],
        "result": "",
        "error": msg,
    }


def _extract_json_object(text: str) -> dict[str, Any]:
    """Best-effort JSON object parser for LLM action responses."""
    raw = text.strip()
    if raw.startswith("```"):
        lines = raw.splitlines()
        raw = "\n".join(
            line for line in lines if not line.strip().startswith("```")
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


_INDEX_ELEMENTS_JS = """() => {
  const sel = 'a, button, input, textarea, select, [role="button"], [role="link"], [role="textbox"], [contenteditable="true"]';
  const els = Array.from(document.querySelectorAll(sel));
  const out = [];
  let idx = 0;
  for (const el of els) {
    if (idx >= 60) break;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    const style = window.getComputedStyle(el);
    if (style.visibility === 'hidden' || style.display === 'none') continue;
    const jid = `j-${idx}`;
    el.setAttribute('data-jarvis-id', jid);
    const tag = el.tagName.toLowerCase();
    const role = el.getAttribute('role') || '';
    const type = el.getAttribute('type') || '';
    const label = (
      el.innerText ||
      el.getAttribute('aria-label') ||
      el.getAttribute('placeholder') ||
      el.getAttribute('name') ||
      el.getAttribute('value') ||
      ''
    ).replace(/\\s+/g, ' ').trim().slice(0, 70);
    const href = tag === 'a' ? (el.getAttribute('href') || '').slice(0, 60) : '';
    let desc = `[${jid}] <${tag}`;
    if (type) desc += ` type=${type}`;
    if (role) desc += ` role=${role}`;
    desc += '>';
    if (label) desc += ` "${label}"`;
    if (href) desc += ` (${href})`;
    out.push(desc);
    idx++;
  }
  return out.join('\\n');
}"""


def _format_aria_snapshot(node: dict[str, Any] | None, max_lines: int = 35) -> str:
    """Flatten a Playwright accessibility snapshot into compact lines."""
    if not node or not isinstance(node, dict):
        return ""
    lines: list[str] = []

    def _walk(curr: dict[str, Any], depth: int) -> None:
        if len(lines) >= max_lines:
            return
        role = curr.get("role", "")
        name = str(curr.get("name", "")).strip()
        if role and (name or role not in {"generic", "none", "RootWebArea"}):
            indent = "  " * min(depth, 4)
            label = f' "{name[:70]}"' if name else ""
            lines.append(f"{indent}{role}{label}")
        for child in curr.get("children") or []:
            if isinstance(child, dict):
                _walk(child, depth + 1)
            if len(lines) >= max_lines:
                break

    _walk(node, 0)
    return "\n".join(lines)


def _resolve_selector(plan: dict[str, Any]) -> str:
    """Resolve `element_id` or `selector` from an LLM plan into a Playwright selector."""
    raw_id = str(plan.get("element_id") or "").strip()
    raw_sel = str(plan.get("selector") or "").strip()
    candidate = raw_id or raw_sel
    if not candidate:
        return ""
    if candidate.startswith("j-") and candidate[2:].isdigit():
        return f'[data-jarvis-id="{candidate}"]'
    return candidate


def _find_chrome_executable() -> str | None:
    """Locate Chrome binary on Windows, macOS, or Linux."""
    env_path = os.environ.get("CHROME_PATH", "").strip()
    if env_path and Path(env_path).is_file():
        return env_path

    candidates: list[Path] = []
    if os.name == "nt":
        for env_var in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
            base = os.environ.get(env_var, "")
            if base:
                candidates.append(Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe")
    else:
        for name in ("google-chrome", "chromium", "chromium-browser", "chrome"):
            found = shutil.which(name)
            if found:
                return found
        candidates.append(Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"))

    for path in candidates:
        if path.is_file():
            return str(path)
    return None


def _default_chrome_profile_dir() -> Path:
    """Return dedicated Chrome user-data-dir for Chrome 136+ remote debugging."""
    if os.name == "nt":
        local_app = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(local_app) / "JARVIS" / "ChromeProfile"
    return Path.home() / ".jarvis" / "chrome-profile"


async def _match_existing_page(
    browser: Any, start_url: str | None, goal: str
) -> tuple[Any | None, Any | None]:
    """Find an existing page matching `start_url` or keywords from `goal`."""
    all_pages: list[tuple[Any, Any]] = []
    for ctx in getattr(browser, "contexts", []):
        for pg in getattr(ctx, "pages", []):
            all_pages.append((ctx, pg))
    if not all_pages:
        return None, None

    if start_url:
        target_host = urlparse(start_url).netloc.lower()
        for ctx, pg in all_pages:
            pg_url = getattr(pg, "url", "") or ""
            if pg_url == start_url or (target_host and urlparse(pg_url).netloc.lower() == target_host):
                return ctx, pg

    stop_words = {"the", "and", "for", "with", "from", "this", "that", "open", "check", "find", "page", "tab"}
    keywords = [
        w.strip(".,!?\"'").lower()
        for w in goal.split()
        if len(w.strip(".,!?\"'")) >= 4 and w.strip(".,!?\"'").lower() not in stop_words
    ]
    if keywords:
        for ctx, pg in all_pages:
            pg_url = (getattr(pg, "url", "") or "").lower()
            try:
                pg_title = (await pg.title()).lower()
            except Exception:
                pg_title = ""
            haystack = f"{pg_url} {pg_title}"
            if any(kw in haystack for kw in keywords):
                return ctx, pg

    return all_pages[0]


class ChromeTakeoverAgent:
    """Controls a live logged-in Chrome instance over CDP and streams step events."""

    def __init__(
        self,
        settings: Settings | None = None,
        event_bus: EventBus | None = None,
        swarm: OpenRouterSwarm | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.event_bus = event_bus or EventBus()
        self.swarm = swarm or OpenRouterSwarm()
        self.cdp_url = self.settings.chrome_cdp_url.rstrip("/")

    async def _emit_ticker(
        self,
        step: int,
        max_steps: int,
        message: str,
        status: str = "running",
        extra: dict[str, Any] | None = None,
    ) -> None:
        """Publish a live step ticker event to EventBus and /ws/hud."""
        payload: dict[str, Any] = {
            "component": "chrome_cdp",
            "step": step,
            "max_steps": max_steps,
            "status": status,
            "message": message,
        }
        if extra:
            payload.update(extra)
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="chrome_cdp",
                payload=payload,
            )
        )

    async def _probe_cdp(self) -> dict[str, Any] | None:
        """Check whether Chrome CDP HTTP endpoint is responding."""
        try:
            async with httpx.AsyncClient(timeout=2.5) as client:
                resp = await client.get(f"{self.cdp_url}/json/version")
                if resp.status_code == 200:
                    data = resp.json()
                    return data if isinstance(data, dict) else {}
        except Exception as exc:
            logger.debug("Chrome CDP probe failed at %s: %s", self.cdp_url, exc)
        return None

    async def get_status(self) -> dict[str, Any]:
        """Return live Chrome CDP connection status, version metadata, and open tabs."""
        version = await self._probe_cdp()
        if version is None:
            return {
                "connected": False,
                "status": "cdp_unavailable",
                "cdp_url": self.cdp_url,
                "browser": "",
                "protocol_version": "",
                "user_agent": "",
                "tab_count": 0,
                "tabs": [],
                "error": _cdp_unavailable_result(self.cdp_url)["error"],
            }

        tabs = await self.list_tabs()
        return {
            "connected": True,
            "status": "connected",
            "cdp_url": self.cdp_url,
            "browser": version.get("Browser", ""),
            "protocol_version": version.get("Protocol-Version", ""),
            "user_agent": version.get("User-Agent", ""),
            "tab_count": len(tabs),
            "tabs": tabs,
        }

    async def launch_chrome(self, start_url: str | None = None) -> dict[str, Any]:
        """Launch Chrome with remote debugging enabled using a dedicated profile dir."""
        existing = await self._probe_cdp()
        if existing is not None:
            return {
                "status": "already_running",
                "cdp_url": self.cdp_url,
                "browser": existing.get("Browser", ""),
            }

        chrome_exe = _find_chrome_executable()
        if not chrome_exe:
            return {
                "status": "error",
                "cdp_url": self.cdp_url,
                "error": "Chrome executable not found. Set CHROME_PATH or install Google Chrome.",
            }

        parsed = urlparse(self.cdp_url)
        port = parsed.port or 9222
        profile_dir = _default_chrome_profile_dir()
        profile_dir.mkdir(parents=True, exist_ok=True)

        cmd = [
            chrome_exe,
            f"--remote-debugging-port={port}",
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
        ]
        if start_url:
            cmd.append(validate_url(start_url))

        try:
            await asyncio.to_thread(
                subprocess.Popen,
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception as exc:
            return {
                "status": "error",
                "cdp_url": self.cdp_url,
                "error": f"Failed to launch Chrome: {exc}",
            }

        for _ in range(10):
            await asyncio.sleep(0.5)
            version = await self._probe_cdp()
            if version is not None:
                return {
                    "status": "launched",
                    "cdp_url": self.cdp_url,
                    "profile_dir": str(profile_dir),
                    "chrome_path": chrome_exe,
                    "browser": version.get("Browser", ""),
                }

        return {
            "status": "launch_pending",
            "cdp_url": self.cdp_url,
            "profile_dir": str(profile_dir),
            "chrome_path": chrome_exe,
        }

    async def list_tabs(self, include_all: bool = False) -> list[dict[str, Any]]:
        """List open browser tabs from the live Chrome CDP endpoint."""
        try:
            async with httpx.AsyncClient(timeout=3.0) as client:
                resp = await client.get(f"{self.cdp_url}/json/list")
                if resp.status_code == 200:
                    items = resp.json()
                    if isinstance(items, list):
                        return [
                            {
                                "id": item.get("id", ""),
                                "title": item.get("title", ""),
                                "url": item.get("url", ""),
                                "type": item.get("type", "page"),
                            }
                            for item in items
                            if isinstance(item, dict)
                            and (include_all or item.get("type") == "page")
                        ]
        except Exception as exc:
            logger.debug("Failed to list Chrome CDP tabs via HTTP: %s", exc)

        # Optional Playwright fallback if HTTP /json/list was blocked
        try:
            from playwright.async_api import async_playwright  # type: ignore[import-not-found]
        except ImportError:
            return []

        try:
            async with async_playwright() as p:
                browser = await p.chromium.connect_over_cdp(self.cdp_url)
                tabs: list[dict[str, Any]] = []
                for ctx_idx, ctx in enumerate(browser.contexts):
                    for page_idx, page in enumerate(ctx.pages):
                        tabs.append(
                            {
                                "id": f"{ctx_idx}:{page_idx}",
                                "title": await page.title(),
                                "url": page.url,
                                "type": "page",
                            }
                        )
                return tabs
        except Exception as exc:
            logger.warning("Playwright CDP list_tabs failed: %s", exc)
            return []

    async def open_url(self, url: str) -> dict[str, Any]:
        """Open a URL in a new tab on the live Chrome instance."""
        url = validate_url(url)
        version = await self._probe_cdp()
        if version is None:
            return _cdp_unavailable_result(self.cdp_url, goal=f"open_url:{url}")

        # Prefer Playwright connect_over_cdp when available
        try:
            from playwright.async_api import async_playwright  # type: ignore[import-not-found]

            async with async_playwright() as p:
                browser = await p.chromium.connect_over_cdp(self.cdp_url)
                created_context = not bool(browser.contexts)
                context = (
                    browser.contexts[0]
                    if browser.contexts
                    else await browser.new_context()
                )
                page = await context.new_page()
                try:
                    await page.goto(url, wait_until="domcontentloaded", timeout=20000)
                    await page.bring_to_front()
                    title = await page.title()
                    await self._emit_ticker(
                        1, 1, f"Opened {url}", status="completed", extra={"url": page.url}
                    )
                    return {
                        "status": "ok",
                        "url": page.url,
                        "title": title,
                        "cdp_url": self.cdp_url,
                    }
                except Exception:
                    try:
                        await page.close()
                    except Exception:
                        pass
                    if created_context:
                        try:
                            await context.close()
                        except Exception:
                            pass
                    raise
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("Playwright open_url failed, trying CDP HTTP: %s", exc)

        # Fallback: Chrome DevTools HTTP /json/new endpoint
        try:
            encoded = quote(url, safe=":/?&=%#")
            async with httpx.AsyncClient(timeout=5.0) as client:
                resp = await client.put(f"{self.cdp_url}/json/new?{encoded}")
                if resp.status_code >= 400:
                    resp = await client.get(f"{self.cdp_url}/json/new?{encoded}")
                if resp.status_code < 400:
                    data = resp.json() if resp.content else {}
                    await self._emit_ticker(
                        1, 1, f"Opened {url}", status="completed", extra={"url": url}
                    )
                    return {
                        "status": "ok",
                        "url": data.get("url", url),
                        "title": data.get("title", ""),
                        "id": data.get("id", ""),
                        "cdp_url": self.cdp_url,
                    }
        except Exception as exc:
            logger.warning("CDP HTTP open_url failed: %s", exc)

        return {
            "status": "error",
            "url": url,
            "cdp_url": self.cdp_url,
            "error": f"Failed to open {url} on Chrome CDP at {self.cdp_url}.",
        }

    def _build_browser_use_llm(self) -> Any | None:
        """Build an OpenRouter-backed ChatOpenAI instance for browser-use if configured."""
        api_key = self.settings.openrouter_api_key
        if not api_key:
            return None

        model_name = (
            self.settings.swarm_models.get("master") or ["z-ai/glm-5.3:free"]
        )[0]
        base_url = self.settings.openrouter_base_url

        chat_cls: Any = None
        for mod_name in ("browser_use.llm", "langchain_openai"):
            try:
                mod = __import__(mod_name, fromlist=["ChatOpenAI"])
                chat_cls = getattr(mod, "ChatOpenAI", None)
                if chat_cls is not None:
                    break
            except ImportError:
                continue

        if chat_cls is None:
            return None

        try:
            return chat_cls(model=model_name, api_key=api_key, base_url=base_url)
        except TypeError:
            try:
                return chat_cls(
                    model=model_name,
                    openai_api_key=api_key,
                    openai_api_base=base_url,
                )
            except Exception as exc:
                logger.debug("Failed to initialize ChatOpenAI for browser-use: %s", exc)
                return None

    async def _run_with_browser_use(
        self, goal: str, start_url: str | None, max_steps: int
    ) -> dict[str, Any] | None:
        """Attempt task execution via browser_use if installed and compatible."""
        try:
            from browser_use import Agent, Browser  # type: ignore[import-not-found]
        except ImportError:
            return None

        browser: Any = None
        try:
            browser = Browser(cdp_url=self.cdp_url)
        except TypeError:
            try:
                from browser_use import BrowserConfig  # type: ignore[import-not-found]

                browser = Browser(config=BrowserConfig(cdp_url=self.cdp_url))
            except Exception as exc:
                logger.info("browser_use Browser/BrowserConfig cdp init unavailable: %s", exc)
                return None
        except Exception as exc:
            logger.info("browser_use Browser(cdp_url=...) init unavailable: %s", exc)
            return None

        task_prompt = f"{goal} (Start URL: {start_url})" if start_url else goal
        steps_log: list[dict[str, Any]] = []
        step_counter = 0

        async def _on_step(*args: Any, **kwargs: Any) -> None:
            nonlocal step_counter
            step_counter += 1
            raw_step = kwargs.get("step_number")
            if raw_step is None and len(args) > 2 and isinstance(args[2], int):
                raw_step = args[2]
            step_num = int(raw_step) if raw_step is not None else step_counter
            url = ""
            thought = f"browser-use step {step_num}"
            if args:
                url = str(getattr(args[0], "url", "") or "")
            if len(args) > 1 and args[1] is not None:
                cs = getattr(args[1], "current_state", None)
                if cs is not None:
                    thought = str(
                        getattr(cs, "next_goal", None)
                        or getattr(cs, "evaluation_previous_goal", None)
                        or thought
                    )
            steps_log.append(
                {"step": step_num, "action": "browser_use", "url": url, "thought": thought}
            )
            await self._emit_ticker(
                step_num,
                max_steps,
                thought[:200],
                status="running",
                extra={"engine": "browser_use", "url": url},
            )

        try:
            await self._emit_ticker(
                1, max_steps, f"Delegating to browser-use: {goal}", status="running"
            )
            llm = self._build_browser_use_llm()
            agent_kwargs: dict[str, Any] = {
                "task": task_prompt,
                "browser": browser,
                "register_new_step_callback": _on_step,
            }
            if llm is not None:
                agent_kwargs["llm"] = llm
            try:
                agent = Agent(**agent_kwargs)
            except TypeError:
                agent_kwargs.pop("register_new_step_callback", None)
                agent = Agent(**agent_kwargs)

            history = await agent.run(max_steps=max_steps)
            final_result = str(
                getattr(history, "final_result", lambda: history)()
                if callable(getattr(history, "final_result", None))
                else history
            )
            if not steps_log:
                steps_log.append({"step": 1, "action": "browser_use", "detail": final_result})
            await self._emit_ticker(
                max_steps, max_steps, f"Completed: {goal}", status="completed"
            )
            return {
                "status": "completed",
                "engine": "browser_use",
                "goal": goal,
                "cdp_url": self.cdp_url,
                "steps": steps_log,
                "result": final_result,
            }
        except Exception as exc:
            logger.warning("browser_use execution failed, falling back to Playwright: %s", exc)
            return None
        finally:
            close_fn = getattr(browser, "close", None)
            if callable(close_fn):
                try:
                    await close_fn()
                except Exception:
                    pass

    async def _run_with_playwright(
        self, goal: str, start_url: str | None, max_steps: int
    ) -> dict[str, Any] | None:
        """Execute a multi-step LLM-guided browser task over Playwright CDP."""
        try:
            from playwright.async_api import async_playwright  # type: ignore[import-not-found]
        except ImportError:
            return None

        steps_log: list[dict[str, Any]] = []
        async with async_playwright() as p:
            browser = await p.chromium.connect_over_cdp(self.cdp_url)
            matched_ctx, matched_page = await _match_existing_page(browser, start_url, goal)
            created_context = matched_ctx is None and not bool(browser.contexts)
            context = matched_ctx or (
                browser.contexts[0]
                if browser.contexts
                else await browser.new_context()
            )
            created_page = matched_page is None and not bool(context.pages)
            page = matched_page or (
                context.pages[0] if context.pages else await context.new_page()
            )

            try:
                await page.bring_to_front()
                if start_url and page.url.rstrip("/") != start_url.rstrip("/"):
                    await self._emit_ticker(
                        0, max_steps, f"Navigating to {start_url}", status="running"
                    )
                    await page.goto(start_url, wait_until="domcontentloaded", timeout=25000)

                for step in range(1, max_steps + 1):
                    title = await page.title()
                    url = page.url
                    try:
                        snippet = await page.evaluate(
                            "() => (document.body && document.body.innerText ? document.body.innerText.slice(0, 1800) : '')"
                        )
                    except Exception:
                        snippet = ""

                    try:
                        indexed_elements = await page.evaluate(_INDEX_ELEMENTS_JS)
                    except Exception:
                        indexed_elements = ""

                    aria_text = ""
                    try:
                        aria_tree = await page.accessibility.snapshot()
                        aria_text = _format_aria_snapshot(aria_tree, max_lines=30)
                    except Exception:
                        aria_text = ""

                    history_lines = []
                    for prev in steps_log[-5:]:
                        line = f"Step {prev['step']}: {prev['action']} - {prev.get('thought', '')}"
                        if prev.get("error"):
                            line += f" [ERROR: {prev['error']}]"
                        history_lines.append(line)
                    history_block = "\n".join(history_lines) or "None yet"

                    images: list[str] | None = None
                    last_had_error = bool(steps_log and steps_log[-1].get("error"))
                    sparse_dom = len((snippet or "").strip()) < 80 and len((indexed_elements or "").splitlines()) < 3
                    if last_had_error or sparse_dom:
                        try:
                            shot = await page.screenshot(type="jpeg", quality=60)
                            images = [base64.b64encode(shot).decode("ascii")]
                        except Exception:
                            images = None

                    prompt = (
                        "You are controlling a live Chrome tab via CDP.\n"
                        f"Goal: {goal}\n"
                        f"Current URL: {url}\n"
                        f"Page Title: {title}\n\n"
                        f"Recent Steps (last 5):\n{history_block}\n\n"
                        f"Interactive Elements (use element_id like 'j-0' or CSS selector):\n"
                        f"{indexed_elements or 'None detected'}\n\n"
                        f"ARIA Snapshot:\n{aria_text or 'Unavailable'}\n\n"
                        f"Visible Text Snippet:\n{snippet}\n\n"
                        "Respond with a JSON object containing:\n"
                        '{"action": "navigate|click|type|press_key|select_option|wait|go_back|scroll_up|scroll_down|done", '
                        '"element_id": "j-0 (optional, preferred for indexed elements)", '
                        '"selector": "css selector if element_id not used", '
                        '"value": "url, text, key name (e.g. Enter), option value, or seconds for wait", '
                        '"thought": "brief step description", '
                        '"result": "final answer if action==done"}'
                    )
                    resp = await self.swarm.chat(
                        tier="vision" if images else "master",
                        messages=[
                            {"role": "system", "content": "Return strict JSON only."},
                            {"role": "user", "content": prompt},
                        ],
                        images=images,
                        json_mode=True,
                    )
                    plan = _extract_json_object(resp.content)
                    action = str(plan.get("action", "done")).lower()
                    thought = str(plan.get("thought") or plan.get("summary") or f"Step {step}")

                    await self._emit_ticker(
                        step,
                        max_steps,
                        thought,
                        status="running",
                        extra={"action": action, "url": url},
                    )
                    steps_log.append(
                        {"step": step, "action": action, "url": url, "thought": thought}
                    )

                    if resp.fallback or action == "done":
                        final_text = str(plan.get("result") or thought)
                        await self._emit_ticker(
                            step,
                            max_steps,
                            f"Finished: {final_text[:120]}",
                            status="completed",
                            extra={"url": url},
                        )
                        return {
                            "status": "completed",
                            "engine": "playwright_cdp",
                            "goal": goal,
                            "cdp_url": self.cdp_url,
                            "final_url": url,
                            "steps": steps_log,
                            "result": final_text,
                        }

                    selector = _resolve_selector(plan)
                    try:
                        if action == "navigate" and plan.get("value"):
                            nav_url = validate_url(str(plan["value"]))
                            await page.goto(
                                nav_url,
                                wait_until="domcontentloaded",
                                timeout=20000,
                            )
                        elif action == "click" and selector:
                            await page.click(selector, timeout=5000)
                        elif action == "type" and selector:
                            await page.fill(
                                selector,
                                str(plan.get("value", "")),
                                timeout=5000,
                            )
                        elif action == "press_key":
                            key = str(plan.get("value") or "Enter")
                            if selector:
                                await page.press(selector, key, timeout=5000)
                            else:
                                await page.keyboard.press(key)
                        elif action == "select_option" and selector:
                            await page.select_option(
                                selector,
                                str(plan.get("value", "")),
                                timeout=5000,
                            )
                        elif action == "wait":
                            secs = min(max(float(plan.get("value") or 1.0), 0.1), 10.0)
                            await asyncio.sleep(secs)
                        elif action == "go_back":
                            await page.go_back(wait_until="domcontentloaded", timeout=15000)
                        elif action == "scroll_up":
                            await page.evaluate("window.scrollBy(0, -600)")
                        elif action in {"scroll_down", "scroll"}:
                            await page.evaluate("window.scrollBy(0, 600)")
                    except Exception as exc:
                        steps_log[-1]["error"] = str(exc)

                await self._emit_ticker(
                    max_steps,
                    max_steps,
                    "Reached max_steps limit.",
                    status="max_steps_reached",
                    extra={"url": page.url},
                )
                return {
                    "status": "max_steps_reached",
                    "engine": "playwright_cdp",
                    "goal": goal,
                    "cdp_url": self.cdp_url,
                    "final_url": page.url,
                    "steps": steps_log,
                    "result": f"Stopped after {max_steps} steps on {page.url}.",
                }
            finally:
                if created_page:
                    try:
                        await page.close()
                    except Exception:
                        pass
                if created_context:
                    try:
                        await context.close()
                    except Exception:
                        pass

    async def run_task(
        self,
        goal: str,
        start_url: str | None = None,
        max_steps: int = 15,
    ) -> dict[str, Any]:
        """Connect to live Chrome CDP and execute a browser goal with live HUD tickers."""
        if start_url:
            start_url = validate_url(start_url)
        await self._emit_ticker(
            0, max_steps, f"Connecting to Chrome CDP at {self.cdp_url}", status="connecting"
        )
        version = await self._probe_cdp()
        if version is None:
            unavailable = _cdp_unavailable_result(self.cdp_url, goal=goal)
            await self.event_bus.publish(
                JarvisEvent(
                    type=EventType.ERROR,
                    source="chrome_cdp",
                    payload={"message": unavailable["error"], "cdp_url": self.cdp_url},
                )
            )
            return unavailable

        bu_result = await self._run_with_browser_use(goal, start_url, max_steps)
        if bu_result is not None:
            return bu_result

        pw_result = await self._run_with_playwright(goal, start_url, max_steps)
        if pw_result is not None:
            return pw_result

        msg = (
            "Chrome CDP is reachable, but neither `browser-use` nor `playwright` is installed. "
            "Install one with `pip install playwright` or `pip install browser-use`."
        )
        await self._emit_ticker(0, max_steps, msg, status="missing_dependency")
        return {
            "status": "missing_dependency",
            "goal": goal,
            "cdp_url": self.cdp_url,
            "steps": [],
            "result": "",
            "error": msg,
        }
