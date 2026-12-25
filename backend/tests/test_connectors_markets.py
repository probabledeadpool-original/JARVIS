"""Unit tests for MarketsNewsConnector using httpx.MockTransport."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from jarvis.config import Settings
from jarvis.connectors.markets_news import MarketsNewsConnector


def _make_connector(
    handler: Any,
    settings: Settings | None = None,
) -> tuple[MarketsNewsConnector, httpx.AsyncClient]:
    transport = httpx.MockTransport(handler)
    client = httpx.AsyncClient(transport=transport)
    connector = MarketsNewsConnector(settings=settings or Settings(), client=client)
    return connector, client


def test_get_crypto_price_binance_and_coingecko() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "data-api.binance.vision":
            assert request.url.params.get("symbol") == "BTCUSDT"
            return httpx.Response(
                200,
                json={
                    "symbol": "BTCUSDT",
                    "lastPrice": "95432.10",
                    "priceChangePercent": "2.45",
                    "highPrice": "96000.00",
                    "lowPrice": "93000.00",
                    "volume": "12345.6",
                },
            )
        if request.url.host == "api.coingecko.com":
            assert request.url.params.get("ids") == "solana"
            return httpx.Response(
                200,
                json={"solana": {"usd": 210.5, "usd_24h_change": -1.25}},
            )
        return httpx.Response(404)

    async def run() -> None:
        connector, client = _make_connector(handler)
        try:
            btc = await connector.get_crypto_price("BTCUSDT")
            assert btc["source"] == "binance"
            assert btc["symbol"] == "BTCUSDT"
            assert btc["price"] == pytest.approx(95432.10)
            assert btc["change_24h_pct"] == pytest.approx(2.45)

            sol = await connector.get_crypto_price("solana")
            assert sol["source"] == "coingecko"
            assert sol["id"] == "solana"
            assert sol["price"] == pytest.approx(210.5)
            assert sol["change_24h_pct"] == pytest.approx(-1.25)
        finally:
            await client.aclose()

    asyncio.run(run())


def test_get_trending_crypto() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v3/search/trending"
        return httpx.Response(
            200,
            json={
                "coins": [
                    {
                        "item": {
                            "id": "bitcoin",
                            "name": "Bitcoin",
                            "symbol": "BTC",
                            "market_cap_rank": 1,
                            "score": 0,
                            "price_btc": 1.0,
                        }
                    }
                ]
            },
        )

    async def run() -> None:
        connector, client = _make_connector(handler)
        try:
            trending = await connector.get_trending_crypto()
            assert len(trending) == 1
            assert trending[0]["id"] == "bitcoin"
            assert trending[0]["symbol"] == "BTC"
        finally:
            await client.aclose()

    asyncio.run(run())


def test_get_forex_rates_frankfurter_and_fallback() -> None:
    def frankfurter_ok(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.frankfurter.dev"
        assert request.url.params.get("base") == "USD"
        assert request.url.params.get("symbols") == "EUR,INR"
        return httpx.Response(
            200,
            json={
                "amount": 1.0,
                "base": "USD",
                "date": "2026-12-25",
                "rates": {"EUR": 0.92, "INR": 84.5},
            },
        )

    def frankfurter_fail_fallback_ok(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.frankfurter.dev":
            return httpx.Response(503, text="Service Unavailable")
        assert request.url.host == "open.er-api.com"
        assert request.url.path == "/v6/latest/USD"
        return httpx.Response(
            200,
            json={
                "result": "success",
                "base_code": "USD",
                "time_last_update_utc": "Fri, 25 Dec 2026 00:00:00 +0000",
                "rates": {"EUR": 0.93, "GBP": 0.79, "INR": 84.6},
            },
        )

    async def run() -> None:
        conn1, client1 = _make_connector(frankfurter_ok)
        try:
            res1 = await conn1.get_forex_rates(base="USD", symbols=["EUR", "INR"])
            assert res1["source"] == "frankfurter"
            assert res1["rates"] == {"EUR": 0.92, "INR": 84.5}
        finally:
            await client1.aclose()

        conn2, client2 = _make_connector(frankfurter_fail_fallback_ok)
        try:
            res2 = await conn2.get_forex_rates(base="USD", symbols=["EUR"])
            assert res2["source"] == "open_er_api"
            assert res2["rates"] == {"EUR": 0.93}
        finally:
            await client2.aclose()

    asyncio.run(run())


def test_get_stock_quote_yahoo_and_finnhub(monkeypatch: pytest.MonkeyPatch) -> None:
    def yahoo_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "query1.finance.yahoo.com"
        assert "Mozilla/5.0" in request.headers.get("User-Agent", "")
        return httpx.Response(
            200,
            json={
                "chart": {
                    "result": [
                        {
                            "meta": {
                                "symbol": "AAPL",
                                "regularMarketPrice": 255.25,
                                "chartPreviousClose": 250.0,
                                "currency": "USD",
                            }
                        }
                    ]
                }
            },
        )

    def finnhub_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "finnhub.io"
        assert request.url.params.get("token") == "test-finnhub-key"
        return httpx.Response(
            200,
            json={"c": 260.0, "d": 2.0, "dp": 0.77, "h": 261.0, "l": 257.5, "pc": 258.0},
        )

    async def run() -> None:
        monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
        conn_y, client_y = _make_connector(yahoo_handler)
        try:
            quote = await conn_y.get_stock_quote("AAPL")
            assert quote["source"] == "yahoo"
            assert quote["price"] == pytest.approx(255.25)
            assert quote["change"] == pytest.approx(5.25)
        finally:
            await client_y.aclose()

        monkeypatch.setenv("FINNHUB_API_KEY", "test-finnhub-key")
        conn_f, client_f = _make_connector(finnhub_handler)
        try:
            quote_f = await conn_f.get_stock_quote("AAPL")
            assert quote_f["source"] == "finnhub"
            assert quote_f["price"] == pytest.approx(260.0)
        finally:
            await client_f.aclose()

    asyncio.run(run())


def test_news_connectors_hn_devto_spaceflight() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "hn.algolia.com":
            return httpx.Response(
                200,
                json={
                    "hits": [
                        {
                            "objectID": "12345",
                            "title": "Show HN: J.A.R.V.I.S.",
                            "url": "https://example.com/jarvis",
                            "author": "vatsal",
                            "points": 420,
                            "num_comments": 55,
                            "created_at": "2026-12-25T10:00:00Z",
                        }
                    ]
                },
            )
        if request.url.host == "dev.to":
            assert request.url.params.get("tag") == "python"
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 99,
                        "title": "Async Python 3.13 Patterns",
                        "url": "https://dev.to/a/async-python",
                        "user": {"username": "pydev"},
                        "tag_list": ["python", "async"],
                        "positive_reactions_count": 88,
                        "published_at": "2026-12-25T09:00:00Z",
                    }
                ],
            )
        if request.url.host == "api.spaceflightnewsapi.net":
            return httpx.Response(
                200,
                json={
                    "count": 1,
                    "results": [
                        {
                            "id": 777,
                            "title": "Starship Orbital Flight",
                            "url": "https://spaceflightnow.com/starship",
                            "news_site": "Spaceflight Now",
                            "summary": "Successful orbital test.",
                            "published_at": "2026-12-25T08:00:00Z",
                        }
                    ],
                },
            )
        return httpx.Response(404)

    async def run() -> None:
        connector, client = _make_connector(handler)
        try:
            hn = await connector.get_hackernews_frontpage(limit=5)
            assert len(hn) == 1
            assert hn[0]["title"] == "Show HN: J.A.R.V.I.S."
            assert hn[0]["points"] == 420

            devto = await connector.get_devto_articles(tag="python", limit=5)
            assert len(devto) == 1
            assert devto[0]["author"] == "pydev"

            space = await connector.get_spaceflight_news(limit=5)
            assert len(space) == 1
            assert space[0]["news_site"] == "Spaceflight Now"
        finally:
            await client.aclose()

    asyncio.run(run())


def test_fetch_rss_and_atom_and_url_validation() -> None:
    rss_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Test RSS</title>
        <item>
          <title>RSS Item One</title>
          <link>https://example.com/rss-1</link>
          <pubDate>Fri, 25 Dec 2026 10:00:00 GMT</pubDate>
          <description>First item summary</description>
        </item>
      </channel>
    </rss>"""

    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <title>Test Atom</title>
      <entry>
        <title>Atom Entry One</title>
        <link rel="alternate" href="https://example.com/atom-1" />
        <updated>2026-12-25T10:00:00Z</updated>
        <summary>Atom summary</summary>
      </entry>
    </feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/rss.xml":
            return httpx.Response(200, text=rss_xml)
        if request.url.path == "/atom.xml":
            return httpx.Response(200, text=atom_xml)
        return httpx.Response(404)

    async def run() -> None:
        connector, client = _make_connector(handler)
        try:
            rss_items = await connector.fetch_rss("https://feeds.example.com/rss.xml")
            assert len(rss_items) == 1
            assert rss_items[0]["title"] == "RSS Item One"
            assert rss_items[0]["link"] == "https://example.com/rss-1"

            atom_items = await connector.fetch_rss("https://feeds.example.com/atom.xml")
            assert len(atom_items) == 1
            assert atom_items[0]["title"] == "Atom Entry One"
            assert atom_items[0]["link"] == "https://example.com/atom-1"

            with pytest.raises(ValueError):
                await connector.fetch_rss("http://169.254.169.254/latest/meta-data/")
            with pytest.raises(ValueError):
                await connector.fetch_rss("file:///etc/passwd")
        finally:
            await client.aclose()

    asyncio.run(run())


def test_fetch_target_value_for_pulse_watcher(monkeypatch: pytest.MonkeyPatch) -> None:
    rss_xml = """<rss version="2.0"><channel>
      <item><title>Release 2.0 Out</title></item>
    </channel></rss>"""

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host
        if host == "data-api.binance.vision":
            return httpx.Response(200, json={"symbol": "BTCUSDT", "lastPrice": "99000.5"})
        if host == "query1.finance.yahoo.com":
            return httpx.Response(
                200,
                json={"chart": {"result": [{"meta": {"regularMarketPrice": 185.75}}]}},
            )
        if host == "api.frankfurter.dev":
            return httpx.Response(200, json={"base": "USD", "rates": {"EUR": 0.91}})
        if host == "hn.algolia.com":
            return httpx.Response(
                200,
                json={"hits": [{"objectID": "1", "title": "Python 3.14 Released"}]},
            )
        if host == "feeds.example.com":
            return httpx.Response(200, text=rss_xml)
        if host == "api.github.com":
            return httpx.Response(
                200,
                json={"tag_name": "v0.5.0", "name": "Winter Release"},
            )
        return httpx.Response(404)

    async def run() -> None:
        monkeypatch.delenv("FINNHUB_API_KEY", raising=False)
        connector, client = _make_connector(handler)
        try:
            assert await connector.fetch_target_value("crypto", "BTCUSDT") == "99000.5"
            assert await connector.fetch_target_value("stock", "NVDA") == "185.75"
            assert await connector.fetch_target_value("forex", "USD/EUR") == "0.91"
            assert await connector.fetch_target_value("hn", "frontpage") == "Python 3.14 Released"
            assert (
                await connector.fetch_target_value("rss", "https://feeds.example.com/rss.xml")
                == "Release 2.0 Out"
            )
            assert (
                await connector.fetch_target_value("github_release", "astral-sh/uv")
                == "v0.5.0 - Winter Release"
            )
            assert await connector.fetch_target_value("unknown_kind", "foo") is None
        finally:
            await client.aclose()

    asyncio.run(run())


def test_connector_aclose_owned_client() -> None:
    async def run() -> None:
        connector = MarketsNewsConnector(settings=Settings())
        assert not connector._client.is_closed
        await connector.aclose()
        assert connector._client.is_closed

    asyncio.run(run())
