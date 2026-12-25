"""Unit tests for ProductivityCommsConnector using httpx.MockTransport."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from jarvis.config import Settings
from jarvis.connectors.productivity_comms import (
    ProductivityCommsConnector,
    _parse_ics_events_fallback,
)


def _make_settings() -> Settings:
    return Settings()


def test_get_weather_open_meteo_success() -> None:
    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "name": "Pilani",
                            "country": "India",
                            "latitude": 28.367,
                            "longitude": 75.604,
                        }
                    ]
                },
            )
        if request.url.host == "api.open-meteo.com":
            assert request.url.params["latitude"] == "28.367"
            assert request.url.params["longitude"] == "75.604"
            return httpx.Response(
                200,
                json={
                    "timezone": "Asia/Kolkata",
                    "current": {"temperature_2m": 24.5, "wind_speed_10m": 8.2},
                    "daily": {"temperature_2m_max": [28.0, 29.0]},
                },
            )
        return httpx.Response(404)

    async def run() -> None:
        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
        result = await conn.get_weather("Pilani")
        assert result["source"] == "open-meteo"
        assert result["city"] == "Pilani"
        assert result["country"] == "India"
        assert result["current"]["temperature_2m"] == 24.5
        assert result["daily"]["temperature_2m_max"] == [28.0, 29.0]
        await conn.aclose()
        assert not client.is_closed
        await client.aclose()

    asyncio.run(run())
    assert len(seen_urls) == 2


def test_get_weather_wttr_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "geocoding-api.open-meteo.com":
            return httpx.Response(503, json={"error": "unavailable"})
        if request.url.host == "wttr.in":
            assert request.url.params["format"] == "j2"
            return httpx.Response(
                200,
                json={
                    "current_condition": [{"temp_C": "22", "humidity": "45"}],
                    "nearest_area": [
                        {
                            "areaName": [{"value": "Pilani"}],
                            "country": [{"value": "India"}],
                        }
                    ],
                    "weather": [{"date": "2026-12-25", "maxtempC": "26"}],
                },
            )
        return httpx.Response(404)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
            result = await conn.get_weather("Pilani")
            assert result["source"] == "wttr.in"
            assert result["city"] == "Pilani"
            assert result["current"]["temp_C"] == "22"

    asyncio.run(run())


def test_get_weather_both_fail_raises() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
            with pytest.raises(RuntimeError, match="Weather lookup failed"):
                await conn.get_weather("Pilani")

    asyncio.run(run())


def test_get_ip_location() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/json":
            return httpx.Response(
                200,
                json={
                    "ip": "203.0.113.10",
                    "city": "Pilani",
                    "region": "Rajasthan",
                    "country": "IN",
                    "loc": "28.3670,75.6040",
                    "org": "AS12345 Example",
                    "timezone": "Asia/Kolkata",
                },
            )
        if request.url.path == "/8.8.8.8/json":
            return httpx.Response(
                200,
                json={
                    "ip": "8.8.8.8",
                    "city": "Mountain View",
                    "region": "California",
                    "country": "US",
                },
            )
        return httpx.Response(404)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
            own = await conn.get_ip_location()
            assert own["ip"] == "203.0.113.10"
            assert own["city"] == "Pilani"
            specific = await conn.get_ip_location("8.8.8.8")
            assert specific["ip"] == "8.8.8.8"
            assert specific["country"] == "US"
            with pytest.raises(ValueError, match="Invalid IP"):
                await conn.get_ip_location("8.8.8.8/evil")

    asyncio.run(run())


def test_github_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    monkeypatch.delenv("GITHUB_PAT", raising=False)

    seen_auth: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_auth.append(request.headers.get("Authorization"))
        if request.url.path == "/repos/octocat/Hello-World":
            return httpx.Response(
                200,
                json={
                    "full_name": "octocat/Hello-World",
                    "description": "My first repository",
                    "html_url": "https://github.com/octocat/Hello-World",
                    "stargazers_count": 42,
                    "forks_count": 7,
                    "open_issues_count": 3,
                    "language": "Python",
                    "default_branch": "main",
                    "updated_at": "2026-12-25T00:00:00Z",
                },
            )
        if request.url.path == "/repos/octocat/Hello-World/releases/latest":
            return httpx.Response(
                200,
                json={
                    "tag_name": "v1.2.3",
                    "name": "Release 1.2.3",
                    "html_url": "https://github.com/octocat/Hello-World/releases/tag/v1.2.3",
                    "published_at": "2026-12-20T10:00:00Z",
                    "prerelease": False,
                    "draft": False,
                    "body": "Bug fixes.",
                },
            )
        if request.url.path == "/notifications":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "1",
                        "reason": "mention",
                        "unread": True,
                        "updated_at": "2026-12-25T09:00:00Z",
                        "subject": {"title": "Fix bug", "type": "Issue"},
                        "repository": {"full_name": "octocat/Hello-World"},
                    }
                ],
            )
        return httpx.Response(404)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
            summary = await conn.github_repo_summary("octocat", "Hello-World")
            assert summary["stars"] == 42
            assert summary["language"] == "Python"

            release = await conn.github_latest_release("octocat", "Hello-World")
            assert release["tag_name"] == "v1.2.3"

            with pytest.raises(ValueError, match="GITHUB_TOKEN"):
                await conn.github_notifications()

            monkeypatch.setenv("GITHUB_PAT", "ghp_test123")
            notifs = await conn.github_notifications()
            assert len(notifs) == 1
            assert notifs[0]["repository"] == "octocat/Hello-World"

    asyncio.run(run())
    assert seen_auth == [None, None, "Bearer ghp_test123"]


def test_parse_ics_feed_and_fallback() -> None:
    sample_ics = (
        "BEGIN:VCALENDAR\r\n"
        "VERSION:2.0\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:evt-1@jarvis\r\n"
        "SUMMARY:CS F213 Lecture\\, Room 1\r\n"
        "DTSTART;TZID=Asia/Kolkata:20261225T100000\r\n"
        "DTEND;TZID=Asia/Kolkata:20261225T110000\r\n"
        "LOCATION:LTC 5101\r\n"
        "DESCRIPTION:Line 1\r\n"
        " continued\\nLine 2\r\n"
        "STATUS:CONFIRMED\r\n"
        "END:VEVENT\r\n"
        "BEGIN:VEVENT\r\n"
        "UID:evt-2@jarvis\r\n"
        "SUMMARY:Second Event\r\n"
        "DTSTART;VALUE=DATE:20261226\r\n"
        "END:VEVENT\r\n"
        "END:VCALENDAR\r\n"
    )

    fallback_events = _parse_ics_events_fallback(sample_ics, limit=1)
    assert len(fallback_events) == 1
    assert fallback_events[0]["uid"] == "evt-1@jarvis"
    assert fallback_events[0]["summary"] == "CS F213 Lecture, Room 1"
    assert fallback_events[0]["dtstart"] == "20261225T100000"
    assert fallback_events[0]["description"] == "Line 1continued\nLine 2"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text=sample_ics)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
            events = await conn.parse_ics_feed("https://example.com/cal.ics", limit=20)
            assert len(events) == 2
            assert events[0]["summary"] == "CS F213 Lecture, Room 1"
            assert events[1]["uid"] == "evt-2@jarvis"

            with pytest.raises(ValueError):
                await conn.parse_ics_feed("http://169.254.169.254/latest/meta-data/")

    asyncio.run(run())


def test_todoist_endpoints(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TODOIST_TOKEN", raising=False)
    captured_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("Authorization") == "Bearer todo_secret"
        if request.method == "GET" and str(request.url) == "https://api.todoist.com/api/v1/tasks":
            return httpx.Response(
                200,
                json={"results": [{"id": "101", "content": "Review JARVIS PR"}], "next_cursor": None},
            )
        if request.method == "POST" and str(request.url) == "https://api.todoist.com/api/v1/tasks":
            body = json.loads(request.content.decode("utf-8"))
            captured_bodies.append(body)
            return httpx.Response(200, json={"id": "102", **body})
        return httpx.Response(404)

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)
            with pytest.raises(ValueError, match="TODOIST_TOKEN"):
                await conn.todoist_list_tasks()
            with pytest.raises(ValueError, match="TODOIST_TOKEN"):
                await conn.todoist_create_task("Test")

            monkeypatch.setenv("TODOIST_TOKEN", "todo_secret")
            tasks = await conn.todoist_list_tasks()
            assert len(tasks) == 1
            assert tasks[0]["id"] == "101"

            created = await conn.todoist_create_task("Finish tests", due_string="today")
            assert created["id"] == "102"
            assert created["due_string"] == "today"

    asyncio.run(run())
    assert captured_bodies == [{"content": "Finish tests", "due_string": "today"}]


def test_discord_and_slack_webhooks() -> None:
    captured: list[tuple[str, dict[str, Any]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append((str(request.url), json.loads(request.content.decode("utf-8"))))
        return httpx.Response(204 if "discord.com" in str(request.url) else 200, text="ok")

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = ProductivityCommsConnector(settings=_make_settings(), client=client)

            d_res = await conn.send_discord_webhook(
                "https://discord.com/api/webhooks/123/abc",
                content="Build passed",
                title="CI Status",
            )
            assert d_res == {"ok": True, "provider": "discord", "status_code": 204}

            s_res = await conn.send_slack_webhook(
                "https://hooks.slack.com/services/T00/B00/XXX",
                text="Deploy complete",
            )
            assert s_res == {"ok": True, "provider": "slack", "status_code": 200}

            with pytest.raises(ValueError):
                await conn.send_discord_webhook("file:///etc/passwd", "bad")
            with pytest.raises(ValueError):
                await conn.send_slack_webhook("http://169.254.169.254/hook", "bad")

    asyncio.run(run())
    assert captured[0][1] == {
        "content": "Build passed",
        "embeds": [{"title": "CI Status", "description": "Build passed"}],
    }
    assert captured[1][1] == {"text": "Deploy complete"}


def test_owned_client_aclose() -> None:
    async def run() -> None:
        conn = ProductivityCommsConnector(settings=_make_settings())
        assert not conn._client.is_closed
        await conn.aclose()
        assert conn._client.is_closed

    asyncio.run(run())
