"""Productivity & communications connectors for PROJECT J.A.R.V.I.S.

Provides async integrations for:
- Weather (Open-Meteo Geocoding + Forecast with wttr.in fallback)
- IP Geolocation (ipinfo.io)
- GitHub REST API (repo summary, latest release, notifications)
- Calendar ICS feeds (icalendar when available, pure-Python VEVENT fallback)
- Todoist API v1 (list & create tasks)
- Discord & Slack incoming webhooks
"""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import quote

import httpx

from jarvis.config import Settings, get_settings, validate_url


_OPEN_METEO_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_OPEN_METEO_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
_WTTR_BASE_URL = "https://wttr.in"
_IPINFO_BASE_URL = "https://ipinfo.io"
_GITHUB_API_BASE_URL = "https://api.github.com"
_TODOIST_TASKS_URL = "https://api.todoist.com/api/v1/tasks"


def _unfold_ics_lines(raw_text: str) -> list[str]:
    """Unfold RFC 5545 folded lines (CRLF/LF followed by space or tab)."""
    normalized = raw_text.replace("\r\n", "\n").replace("\r", "\n")
    unfolded = re.sub(r"\n[ \t]", "", normalized)
    return unfolded.split("\n")


def _unescape_ics_value(value: str) -> str:
    """Unescape standard RFC 5545 text escape sequences."""
    return (
        value.replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
    )


def _parse_ics_events_fallback(raw_text: str, limit: int = 20) -> list[dict[str, Any]]:
    """Pure-Python RFC 5545 VEVENT parser with zero external dependencies."""
    if limit <= 0:
        return []

    events: list[dict[str, Any]] = []
    current: dict[str, str] | None = None

    for line in _unfold_ics_lines(raw_text):
        stripped = line.strip()
        if not stripped:
            continue
        upper = stripped.upper()
        if upper == "BEGIN:VEVENT":
            current = {}
            continue
        if upper == "END:VEVENT":
            if current is not None:
                events.append(
                    {
                        "uid": current.get("UID", ""),
                        "summary": current.get("SUMMARY", ""),
                        "dtstart": current.get("DTSTART", ""),
                        "dtend": current.get("DTEND", ""),
                        "location": current.get("LOCATION", ""),
                        "description": current.get("DESCRIPTION", ""),
                        "status": current.get("STATUS", ""),
                    }
                )
                current = None
                if len(events) >= limit:
                    break
            continue
        if current is None or ":" not in line:
            continue

        raw_key, raw_val = line.split(":", 1)
        prop_name = raw_key.split(";", 1)[0].strip().upper()
        if prop_name in {
            "UID",
            "SUMMARY",
            "DTSTART",
            "DTEND",
            "LOCATION",
            "DESCRIPTION",
            "STATUS",
        }:
            current[prop_name] = _unescape_ics_value(raw_val.strip())

    return events


def _parse_ics_events_with_icalendar(
    raw_text: str, limit: int = 20
) -> list[dict[str, Any]] | None:
    """Parse VEVENT blocks using `icalendar` if installed; return None if unavailable."""
    try:
        from icalendar import Calendar  # type: ignore[import-not-found]
    except ImportError:
        return None

    if limit <= 0:
        return []

    cal = Calendar.from_ical(raw_text)
    events: list[dict[str, Any]] = []
    for component in cal.walk():
        if component.name != "VEVENT":
            continue
        dtstart = component.get("DTSTART")
        dtend = component.get("DTEND")
        events.append(
            {
                "uid": str(component.get("UID", "")),
                "summary": str(component.get("SUMMARY", "")),
                "dtstart": str(dtstart.dt.isoformat() if hasattr(dtstart, "dt") and hasattr(dtstart.dt, "isoformat") else (dtstart.dt if dtstart is not None else "")),
                "dtend": str(dtend.dt.isoformat() if hasattr(dtend, "dt") and hasattr(dtend.dt, "isoformat") else (dtend.dt if dtend is not None else "")),
                "location": str(component.get("LOCATION", "")),
                "description": str(component.get("DESCRIPTION", "")),
                "status": str(component.get("STATUS", "")),
            }
        )
        if len(events) >= limit:
            break
    return events


class ProductivityCommsConnector:
    """Async connector for weather, IP geolocation, GitHub, ICS, Todoist, and webhooks."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        """Initialize the connector with optional Settings and shared httpx.AsyncClient."""
        self.settings = settings or get_settings()
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=15.0, follow_redirects=True)

    async def __aenter__(self) -> "ProductivityCommsConnector":
        return self

    async def __aexit__(self, *_: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the owned HTTP client if this connector created it."""
        if self._owns_client and not self._client.is_closed:
            await self._client.aclose()

    def _get_github_token(self) -> str:
        """Resolve GitHub token from settings or environment."""
        return (
            getattr(self.settings, "github_token", "")
            or os.environ.get("GITHUB_TOKEN", "")
            or os.environ.get("GITHUB_PAT", "")
        ).strip()

    def _get_todoist_token(self) -> str:
        """Resolve Todoist token from settings or environment."""
        return (
            getattr(self.settings, "todoist_token", "")
            or os.environ.get("TODOIST_TOKEN", "")
        ).strip()

    def _github_headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "PROJECT-JARVIS",
        }
        token = self._get_github_token()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    async def get_weather(
        self,
        city: str = "Pilani",
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> dict[str, Any]:
        """Fetch current weather and short forecast via Open-Meteo with wttr.in fallback."""
        resolved_city = (city or "Pilani").strip()
        resolved_country = ""
        lat = latitude
        lon = longitude

        try:
            if lat is None or lon is None:
                geo_resp = await self._client.get(
                    _OPEN_METEO_GEOCODE_URL,
                    params={
                        "name": resolved_city,
                        "count": 1,
                        "language": "en",
                        "format": "json",
                    },
                )
                geo_resp.raise_for_status()
                geo_data = geo_resp.json()
                results = geo_data.get("results") or []
                if not results:
                    raise ValueError(f"No Open-Meteo geocoding results for '{resolved_city}'.")
                top = results[0]
                lat = float(top["latitude"])
                lon = float(top["longitude"])
                resolved_city = str(top.get("name") or resolved_city)
                resolved_country = str(top.get("country") or "")

            forecast_resp = await self._client.get(
                _OPEN_METEO_FORECAST_URL,
                params={
                    "latitude": lat,
                    "longitude": lon,
                    "current": (
                        "temperature_2m,relative_humidity_2m,apparent_temperature,"
                        "precipitation,weather_code,wind_speed_10m"
                    ),
                    "daily": (
                        "temperature_2m_max,temperature_2m_min,"
                        "precipitation_probability_max,weather_code"
                    ),
                    "timezone": "auto",
                    "forecast_days": 3,
                },
            )
            forecast_resp.raise_for_status()
            forecast = forecast_resp.json()
            return {
                "source": "open-meteo",
                "city": resolved_city,
                "country": resolved_country,
                "latitude": lat,
                "longitude": lon,
                "timezone": forecast.get("timezone", ""),
                "current": forecast.get("current", {}),
                "daily": forecast.get("daily", {}),
            }
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as open_meteo_exc:
            try:
                wttr_url = f"{_WTTR_BASE_URL}/{quote(resolved_city, safe='')}?format=j2"
                wttr_resp = await self._client.get(
                    wttr_url, headers={"Accept": "application/json"}
                )
                wttr_resp.raise_for_status()
                wttr_data = wttr_resp.json()
                current_list = wttr_data.get("current_condition") or [{}]
                area_list = wttr_data.get("nearest_area") or [{}]
                area = area_list[0] if area_list else {}
                area_name = (
                    (area.get("areaName") or [{}])[0].get("value") or resolved_city
                )
                country_name = (
                    (area.get("country") or [{}])[0].get("value") or resolved_country
                )
                return {
                    "source": "wttr.in",
                    "city": area_name,
                    "country": country_name,
                    "latitude": lat,
                    "longitude": lon,
                    "current": current_list[0],
                    "daily": wttr_data.get("weather", []),
                }
            except (httpx.HTTPError, ValueError, KeyError, TypeError) as wttr_exc:
                raise RuntimeError(
                    f"Weather lookup failed for '{resolved_city}': "
                    f"open-meteo={open_meteo_exc}; wttr.in={wttr_exc}"
                ) from wttr_exc

    async def get_ip_location(self, ip: str = "") -> dict[str, Any]:
        """Look up IP geolocation via ipinfo.io."""
        cleaned_ip = ip.strip()
        if cleaned_ip:
            if any(ch.isspace() or ch in "/?#" for ch in cleaned_ip):
                raise ValueError("Invalid IP address.")
            url = f"{_IPINFO_BASE_URL}/{quote(cleaned_ip, safe=':')}/json"
        else:
            url = f"{_IPINFO_BASE_URL}/json"

        resp = await self._client.get(url, headers={"Accept": "application/json"})
        resp.raise_for_status()
        data = resp.json()
        return {
            "ip": data.get("ip", cleaned_ip),
            "city": data.get("city", ""),
            "region": data.get("region", ""),
            "country": data.get("country", ""),
            "loc": data.get("loc", ""),
            "org": data.get("org", ""),
            "timezone": data.get("timezone", ""),
            "raw": data,
        }

    async def github_repo_summary(self, owner: str, repo: str) -> dict[str, Any]:
        """Fetch GitHub repository metadata summary."""
        url = f"{_GITHUB_API_BASE_URL}/repos/{quote(owner.strip(), safe='')}/{quote(repo.strip(), safe='')}"
        resp = await self._client.get(url, headers=self._github_headers())
        resp.raise_for_status()
        data = resp.json()
        return {
            "full_name": data.get("full_name", f"{owner}/{repo}"),
            "description": data.get("description") or "",
            "html_url": data.get("html_url", ""),
            "stars": data.get("stargazers_count", 0),
            "forks": data.get("forks_count", 0),
            "open_issues": data.get("open_issues_count", 0),
            "language": data.get("language") or "",
            "default_branch": data.get("default_branch", "main"),
            "updated_at": data.get("updated_at", ""),
        }

    async def github_latest_release(self, owner: str, repo: str) -> dict[str, Any]:
        """Fetch the latest GitHub release for a repository."""
        url = (
            f"{_GITHUB_API_BASE_URL}/repos/"
            f"{quote(owner.strip(), safe='')}/{quote(repo.strip(), safe='')}/releases/latest"
        )
        resp = await self._client.get(url, headers=self._github_headers())
        resp.raise_for_status()
        data = resp.json()
        return {
            "tag_name": data.get("tag_name", ""),
            "name": data.get("name") or "",
            "html_url": data.get("html_url", ""),
            "published_at": data.get("published_at", ""),
            "prerelease": bool(data.get("prerelease", False)),
            "draft": bool(data.get("draft", False)),
            "body": data.get("body") or "",
        }

    async def github_notifications(self) -> list[dict[str, Any]]:
        """Fetch unread GitHub notifications (requires GITHUB_TOKEN or GITHUB_PAT)."""
        if not self._get_github_token():
            raise ValueError("GITHUB_TOKEN or GITHUB_PAT is required for github_notifications.")
        url = f"{_GITHUB_API_BASE_URL}/notifications"
        resp = await self._client.get(url, headers=self._github_headers())
        resp.raise_for_status()
        items = resp.json()
        if not isinstance(items, list):
            return []
        return [
            {
                "id": item.get("id", ""),
                "reason": item.get("reason", ""),
                "unread": bool(item.get("unread", False)),
                "updated_at": item.get("updated_at", ""),
                "subject": item.get("subject", {}),
                "repository": (item.get("repository") or {}).get("full_name", ""),
            }
            for item in items
        ]

    async def parse_ics_feed(self, ics_url: str, limit: int = 20) -> list[dict[str, Any]]:
        """Validate URL, fetch an ICS feed, and parse VEVENT entries."""
        validated_url = validate_url(ics_url)
        resp = await self._client.get(validated_url)
        resp.raise_for_status()
        text = resp.text

        parsed = _parse_ics_events_with_icalendar(text, limit=limit)
        if parsed is not None:
            return parsed
        return _parse_ics_events_fallback(text, limit=limit)

    async def todoist_list_tasks(self) -> list[dict[str, Any]]:
        """List active tasks from Todoist API v1 when TODOIST_TOKEN is configured."""
        token = self._get_todoist_token()
        if not token:
            raise ValueError("TODOIST_TOKEN is required for todoist_list_tasks.")
        resp = await self._client.get(
            _TODOIST_TASKS_URL,
            headers={"Authorization": f"Bearer {token}"},
        )
        resp.raise_for_status()
        data = resp.json()
        if isinstance(data, dict):
            results = data.get("results") or []
            return list(results) if isinstance(results, list) else []
        if isinstance(data, list):
            return data
        return []

    async def todoist_create_task(
        self, content: str, due_string: str | None = None
    ) -> dict[str, Any]:
        """Create a task via Todoist API v1 when TODOIST_TOKEN is configured."""
        token = self._get_todoist_token()
        if not token:
            raise ValueError("TODOIST_TOKEN is required for todoist_create_task.")
        payload: dict[str, Any] = {"content": content}
        if due_string:
            payload["due_string"] = due_string
        resp = await self._client.post(
            _TODOIST_TASKS_URL,
            headers={"Authorization": f"Bearer {token}"},
            json=payload,
        )
        resp.raise_for_status()
        return resp.json()

    async def send_discord_webhook(
        self,
        webhook_url: str,
        content: str,
        title: str | None = None,
    ) -> dict[str, Any]:
        """Validate URL and post a message (with optional embed title) to a Discord webhook."""
        validated_url = validate_url(webhook_url)
        payload: dict[str, Any] = {"content": content}
        if title:
            payload["embeds"] = [{"title": title, "description": content}]
        resp = await self._client.post(validated_url, json=payload)
        resp.raise_for_status()
        return {
            "ok": True,
            "provider": "discord",
            "status_code": resp.status_code,
        }

    async def send_slack_webhook(self, webhook_url: str, text: str) -> dict[str, Any]:
        """Validate URL and post a text message to a Slack incoming webhook."""
        validated_url = validate_url(webhook_url)
        resp = await self._client.post(validated_url, json={"text": text})
        resp.raise_for_status()
        return {
            "ok": True,
            "provider": "slack",
            "status_code": resp.status_code,
        }
