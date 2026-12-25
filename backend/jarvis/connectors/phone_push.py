"""Phone push notification and mobile camera connector for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import os
from typing import Any

import httpx

from ..config import Settings, get_settings, validate_url
from ..events import EventBus


class PhonePushConnector:
    """Async connector for ntfy, Telegram Bot API, Gotify, and phone IP cameras."""

    def __init__(
        self,
        settings: Settings | None = None,
        event_bus: EventBus | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.event_bus = event_bus
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0)

    def _resolve_telegram_token(
        self, bot_token: str | None, *, required: bool = True
    ) -> str:
        token = (
            (bot_token or "").strip()
            or str(getattr(self.settings, "telegram_bot_token", "") or "").strip()
            or os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        )
        if required and not token:
            raise ValueError(
                "Telegram bot_token is required (pass bot_token or set TELEGRAM_BOT_TOKEN)."
            )
        return token

    async def send_ntfy(
        self,
        topic: str,
        message: str,
        title: str = "J.A.R.V.I.S.",
        priority: int = 3,
        actions: list[dict[str, Any]] | None = None,
        base_url: str = "https://ntfy.sh",
    ) -> dict[str, Any]:
        """Send a push notification via ntfy JSON API (supports interactive actions)."""
        clean_base = validate_url(base_url).rstrip("/")
        clean_topic = topic.strip()
        if not clean_topic:
            raise ValueError("ntfy topic must not be empty.")

        payload: dict[str, Any] = {
            "topic": clean_topic,
            "message": message,
            "title": title,
            "priority": max(1, min(5, int(priority))),
        }
        if actions:
            payload["actions"] = actions

        resp = await self._client.post(f"{clean_base}/", json=payload)
        resp.raise_for_status()
        if not resp.content:
            return {"ok": True, "status": resp.status_code}
        return resp.json()

    async def send_telegram(
        self,
        chat_id: int | str,
        text: str,
        bot_token: str | None = None,
    ) -> dict[str, Any]:
        """Send a message via Telegram Bot API sendMessage."""
        token = self._resolve_telegram_token(bot_token)
        url = validate_url(f"https://api.telegram.org/bot{token}/sendMessage")
        resp = await self._client.post(
            url,
            json={"chat_id": chat_id, "text": text},
        )
        resp.raise_for_status()
        return resp.json()

    async def poll_telegram(
        self,
        offset: int | None = None,
        timeout: int = 5,
        bot_token: str | None = None,
    ) -> list[dict[str, Any]]:
        """Long-poll Telegram Bot API getUpdates and return the update list."""
        token = self._resolve_telegram_token(bot_token)
        url = validate_url(f"https://api.telegram.org/bot{token}/getUpdates")
        params: dict[str, Any] = {"timeout": max(0, int(timeout))}
        if offset is not None:
            params["offset"] = int(offset)

        resp = await self._client.get(
            url,
            params=params,
            timeout=max(float(timeout) + 5.0, 10.0),
        )
        resp.raise_for_status()
        data = resp.json()
        result = data.get("result", [])
        return list(result) if isinstance(result, list) else []

    async def send_gotify(
        self,
        base_url: str,
        app_token: str,
        title: str,
        message: str,
        priority: int = 5,
    ) -> dict[str, Any]:
        """Send a push notification to a self-hosted Gotify server."""
        clean_base = validate_url(base_url).rstrip("/")
        clean_token = app_token.strip()
        if not clean_token:
            raise ValueError("Gotify app_token must not be empty.")

        resp = await self._client.post(
            f"{clean_base}/message",
            headers={"X-Gotify-Key": clean_token},
            json={
                "title": title,
                "message": message,
                "priority": int(priority),
            },
        )
        resp.raise_for_status()
        if not resp.content:
            return {"ok": True, "status": resp.status_code}
        return resp.json()

    def build_phone_camera_urls(
        self,
        phone_ip: str,
        app: str = "ip_webcam",
        port: int | None = None,
    ) -> dict[str, Any]:
        """Build validated MJPEG, snapshot, and RTSP URLs for IP Webcam or DroidCam."""
        clean_ip = phone_ip.strip()
        if not clean_ip or any(ch.isspace() or ord(ch) < 32 for ch in clean_ip):
            raise ValueError("phone_ip must be a valid non-empty IP or hostname.")

        app_key = app.strip().lower()
        if app_key == "ip_webcam":
            resolved_port = 8080 if port is None else int(port)
            mjpeg_url = f"http://{clean_ip}:{resolved_port}/video"
            snapshot_url = f"http://{clean_ip}:{resolved_port}/shot.jpg"
            rtsp_url = f"rtsp://{clean_ip}:{resolved_port}/h264_ulaw.sdp"
        elif app_key == "droidcam":
            resolved_port = 4747 if port is None else int(port)
            mjpeg_url = f"http://{clean_ip}:{resolved_port}/video"
            snapshot_url = f"http://{clean_ip}:{resolved_port}/cam/1/frame.jpg"
            rtsp_url = f"rtsp://{clean_ip}:{resolved_port}/mjpegfeed"
        else:
            raise ValueError(
                f"Unsupported phone camera app '{app}'. Use 'ip_webcam' or 'droidcam'."
            )

        return {
            "app": app_key,
            "phone_ip": clean_ip,
            "port": resolved_port,
            "mjpeg_url": validate_url(mjpeg_url, allowed_schemes=("http", "https")),
            "snapshot_url": validate_url(snapshot_url, allowed_schemes=("http", "https")),
            "rtsp_url": validate_url(rtsp_url, allowed_schemes=("rtsp", "rtsps")),
        }

    async def grab_ip_webcam_snapshot(
        self, phone_ip: str, port: int = 8080
    ) -> bytes:
        """Fetch a single JPEG snapshot frame from Android IP Webcam."""
        urls = self.build_phone_camera_urls(phone_ip, app="ip_webcam", port=port)
        resp = await self._client.get(urls["snapshot_url"])
        resp.raise_for_status()
        return resp.content

    def status(self) -> dict[str, Any]:
        """Return readiness metadata for the phone push connector."""
        return {
            "available": True,
            "telegram_configured": bool(
                self._resolve_telegram_token(None, required=False)
            ),
            "client_open": not self._client.is_closed,
        }

    async def aclose(self) -> None:
        """Close the underlying httpx.AsyncClient if owned by this connector."""
        if self._owns_client and not self._client.is_closed:
            await self._client.aclose()
