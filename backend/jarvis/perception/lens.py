"""Feature 3 — Google Lens Visual Search & Vision Swarm Fallback."""

from __future__ import annotations

import asyncio
import base64
import io
import logging
from typing import Any

import httpx

from ..config import Settings, validate_url
from ..events import EventBus, EventType, JarvisEvent
from ..llm_swarm import OpenRouterSwarm

logger = logging.getLogger(__name__)


def _encode_and_crop_sync(
    image_bytes: bytes,
    crop_box: tuple[int, int, int, int] | None = None,
) -> str:
    """Optionally crop/normalize image bytes with PIL and return base64 JPEG string."""
    try:
        from PIL import Image  # type: ignore[import-not-found]

        with Image.open(io.BytesIO(image_bytes)) as img:
            if crop_box is not None:
                img = img.crop(crop_box)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, format="JPEG", quality=85)
            return base64.b64encode(buf.getvalue()).decode("ascii")
    except ImportError:
        return base64.b64encode(image_bytes).decode("ascii")
    except Exception as exc:
        logger.debug("PIL crop/encode failed (%s); using raw base64.", exc)
        return base64.b64encode(image_bytes).decode("ascii")


class VisualSearchService:
    """Identifies objects/products via SerpApi Google Lens or Vision Swarm fallback."""

    def __init__(
        self,
        settings: Settings,
        swarm: OpenRouterSwarm,
        event_bus: EventBus | None = None,
    ) -> None:
        self.settings = settings
        self.swarm = swarm
        self.event_bus = event_bus

    async def _query_serpapi_lens(self, image_url: str) -> dict[str, Any] | None:
        """Query SerpApi Google Lens via google-search-results or httpx."""
        api_key = self.settings.serpapi_api_key
        if not api_key or not image_url:
            return None

        try:
            from serpapi import GoogleSearch  # type: ignore[import-not-found]

            def _run_serpapi() -> dict[str, Any]:
                search = GoogleSearch(
                    {
                        "engine": "google_lens",
                        "url": image_url,
                        "api_key": api_key,
                    }
                )
                return dict(search.get_dict())

            return await asyncio.to_thread(_run_serpapi)
        except ImportError:
            pass
        except Exception as exc:
            logger.warning("SerpApi SDK call failed: %s", exc)

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                resp = await client.get(
                    "https://serpapi.com/search.json",
                    params={
                        "engine": "google_lens",
                        "url": image_url,
                        "api_key": api_key,
                    },
                )
                if resp.status_code < 400:
                    return dict(resp.json())
        except Exception as exc:
            logger.warning("SerpApi HTTP call failed: %s", exc)

        return None

    async def search_image(
        self,
        image_bytes: bytes | None = None,
        image_url: str | None = None,
        query: str = "What is this?",
        crop_box: tuple[int, int, int, int] | None = None,
    ) -> dict[str, Any]:
        """Identify product, specs, and pricing from image bytes or URL."""
        if not image_bytes and not image_url:
            raise ValueError("Either image_bytes or image_url must be provided.")
        if image_url is not None:
            image_url = validate_url(image_url)

        image_ref: str
        if image_bytes is not None:
            b64 = await asyncio.to_thread(_encode_and_crop_sync, image_bytes, crop_box)
            image_ref = f"data:image/jpeg;base64,{b64}"
        else:
            image_ref = str(image_url)

        if self.settings.serpapi_api_key and image_url:
            lens_data = await self._query_serpapi_lens(image_url)
            if lens_data:
                matches = lens_data.get("visual_matches") or []
                knowledge = lens_data.get("knowledge_graph") or []
                result: dict[str, Any] = {
                    "provider": "serpapi_google_lens",
                    "query": query,
                    "visual_matches": matches[:10],
                    "knowledge_graph": knowledge,
                    "summary": (
                        matches[0].get("title", "")
                        if matches and isinstance(matches[0], dict)
                        else "Google Lens results retrieved."
                    ),
                }
                await self._publish_status(result)
                return result

        prompt = (
            f"User query: {query}\n"
            "Identify the product or object in this image. Provide its likely name/brand, "
            "key specifications, and estimated pricing range if applicable."
        )
        swarm_resp = await self.swarm.chat(
            tier="vision",
            messages=[{"role": "user", "content": prompt}],
            images=[image_ref],
        )
        result = {
            "provider": "swarm_vision",
            "query": query,
            "summary": swarm_resp.content,
            "model": swarm_resp.model,
            "fallback": swarm_resp.fallback,
        }
        await self._publish_status(result)
        return result

    async def _publish_status(self, result: dict[str, Any]) -> None:
        if self.event_bus is None:
            return
        await self.event_bus.publish(
            JarvisEvent(
                type=EventType.SYSTEM_STATUS,
                source="lens",
                payload={
                    "action": "visual_search",
                    "provider": result.get("provider", ""),
                    "query": result.get("query", ""),
                },
            )
        )
