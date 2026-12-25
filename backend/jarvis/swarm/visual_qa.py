"""Feature 11: Visual QA & Self-Healing UI Loop via Playwright + Vision LLM."""

from __future__ import annotations

import base64
import logging
from typing import Any

from ..config import Settings, validate_url
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

logger = logging.getLogger(__name__)


class VisualQALoop:
    """Audits a running UI URL for console/hydration errors and layout issues."""

    def __init__(
        self,
        settings: Settings,
        swarm: OpenRouterSwarm,
        event_bus: EventBus,
    ) -> None:
        self.settings = settings
        self.swarm = swarm
        self.event_bus = event_bus

    async def audit_url(self, url: str = "http://localhost:3000") -> dict[str, Any]:
        """Inspect url with Playwright (desktop + mobile) and generate vision-based fixes."""
        url = validate_url(url)
        try:
            from playwright.async_api import async_playwright  # type: ignore[import-not-found]
        except ImportError:
            return {
                "ok": False,
                "playwright_installed": False,
                "url": url,
                "console_errors": [],
                "page_errors": [],
                "screenshots": {},
                "fix_instructions": (
                    "Playwright is not installed; install playwright and run "
                    "`playwright install chromium` to enable Visual QA."
                ),
            }

        console_errors: list[str] = []
        page_errors: list[str] = []
        desktop_b64 = ""
        mobile_b64 = ""

        async with async_playwright() as pw:
            browser = None
            connected_cdp = False
            cdp_url = getattr(self.settings, "chrome_cdp_url", "")
            if cdp_url:
                try:
                    browser = await pw.chromium.connect_over_cdp(cdp_url)
                    connected_cdp = True
                except Exception:
                    browser = None

            if browser is None:
                try:
                    browser = await pw.chromium.launch(headless=True)
                except Exception as exc:
                    return {
                        "url": url,
                        "status": "playwright_browser_missing",
                        "console_errors": [],
                        "page_errors": [],
                        "desktop_screenshot_b64": "",
                        "mobile_screenshot_b64": "",
                        "fix_instructions": (
                            f"Playwright browser unavailable ({exc}); "
                            "run `python -m playwright install chromium` or start Chrome with --remote-debugging-port=9222."
                        ),
                    }

            context = None
            page = None
            try:
                context = await browser.new_context(
                    viewport={"width": 1440, "height": 900}
                )
                page = await context.new_page()

                def _on_console(msg: Any) -> None:
                    if getattr(msg, "type", "") == "error":
                        console_errors.append(str(getattr(msg, "text", msg)))

                def _on_page_error(err: Any) -> None:
                    page_errors.append(str(err))

                page.on("console", _on_console)
                page.on("pageerror", _on_page_error)

                await page.goto(url, wait_until="load", timeout=20000)
                desktop_bytes = await page.screenshot(full_page=False)
                desktop_b64 = base64.b64encode(desktop_bytes).decode("ascii")

                await page.set_viewport_size({"width": 390, "height": 844})
                mobile_bytes = await page.screenshot(full_page=False)
                mobile_b64 = base64.b64encode(mobile_bytes).decode("ascii")
            finally:
                if page is not None:
                    try:
                        await page.close()
                    except Exception:
                        pass
                if context is not None:
                    try:
                        await context.close()
                    except Exception:
                        pass
                if not connected_cdp:
                    await browser.close()

        images = [img for img in (desktop_b64, mobile_b64) if img]
        prompt = (
            f"Audit the UI at {url} across desktop (1440x900) and mobile (390x844).\n"
            f"Console errors ({len(console_errors)}): {console_errors[:10]}\n"
            f"Page/hydration errors ({len(page_errors)}): {page_errors[:10]}\n"
            "Provide concrete, actionable code fix instructions for any visual, "
            "responsive layout, hydration, or runtime issues."
        )
        resp = await self.swarm.chat(
            tier="vision",
            messages=[
                {
                    "role": "system",
                    "content": "You are a senior frontend & UI QA engineer.",
                },
                {"role": "user", "content": prompt},
            ],
            images=images or None,
        )

        has_errors = bool(console_errors or page_errors)
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.ERROR if has_errors else EventType.SYSTEM_STATUS,
                source="visual_qa",
                payload={
                    "url": url,
                    "console_errors": len(console_errors),
                    "page_errors": len(page_errors),
                },
            )
        )

        return {
            "ok": not has_errors,
            "playwright_installed": True,
            "url": url,
            "console_errors": console_errors,
            "page_errors": page_errors,
            "screenshots": {
                "desktop_b64": desktop_b64,
                "mobile_b64": mobile_b64,
            },
            "fix_instructions": resp.content,
            "model": resp.model,
            "fallback": resp.fallback,
        }
