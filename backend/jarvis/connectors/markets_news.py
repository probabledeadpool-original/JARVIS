"""Markets, finance, tech news, and RSS connectors for PROJECT J.A.R.V.I.S."""

from __future__ import annotations

import logging
import os
import xml.etree.ElementTree as ET
from typing import Any

import httpx

from ..config import Settings, get_settings, validate_url

logger = logging.getLogger(__name__)

_BROWSER_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

_BINANCE_QUOTE_SUFFIXES = ("USDT", "USDC", "BUSD", "FDUSD", "TUSD", "BTC", "ETH", "BNB")


def _local_tag(tag: str) -> str:
    """Strip XML namespace prefix from an ElementTree tag name."""
    if "}" in tag:
        return tag.split("}", 1)[1]
    return tag


def _is_binance_pair(symbol_or_id: str) -> bool:
    """Return True if symbol_or_id looks like a Binance trading pair (e.g. BTCUSDT)."""
    cleaned = symbol_or_id.strip()
    if not cleaned or not cleaned.isalnum():
        return False
    upper = cleaned.upper()
    if any(upper.endswith(suffix) and len(upper) > len(suffix) for suffix in _BINANCE_QUOTE_SUFFIXES):
        # CoinGecko IDs are lowercase words (e.g. 'bitcoin'); pairs are uppercase or end in stablecoins
        if cleaned.isupper() or upper.endswith(("USDT", "USDC", "BUSD", "FDUSD", "TUSD")):
            return True
    return False


def _parse_rss_or_atom(xml_text: str, limit: int) -> list[dict[str, Any]]:
    """Parse RSS 2.0 or Atom XML text into a normalized list of feed items."""
    root = ET.fromstring(xml_text)
    root_name = _local_tag(root.tag).lower()
    items: list[dict[str, Any]] = []

    if root_name == "feed":
        # Atom feed
        for entry in root:
            if _local_tag(entry.tag).lower() != "entry":
                continue
            title = ""
            link = ""
            published = ""
            summary = ""
            for child in entry:
                cname = _local_tag(child.tag).lower()
                if cname == "title" and child.text:
                    title = child.text.strip()
                elif cname == "link":
                    href = child.attrib.get("href", "").strip()
                    rel = child.attrib.get("rel", "alternate").lower()
                    if href and (not link or rel == "alternate"):
                        link = href
                elif cname in ("published", "updated") and child.text and not published:
                    published = child.text.strip()
                elif cname in ("summary", "content") and child.text and not summary:
                    summary = child.text.strip()
            items.append(
                {
                    "title": title,
                    "link": link,
                    "published": published,
                    "summary": summary,
                }
            )
            if len(items) >= limit:
                break
        return items

    # RSS 2.0 (or RSS 1.0)
    channel = None
    for child in root:
        if _local_tag(child.tag).lower() == "channel":
            channel = child
            break
    container = channel if channel is not None else root

    for entry in container:
        if _local_tag(entry.tag).lower() != "item":
            continue
        title = ""
        link = ""
        published = ""
        summary = ""
        for child in entry:
            cname = _local_tag(child.tag).lower()
            if cname == "title" and child.text:
                title = child.text.strip()
            elif cname == "link" and child.text:
                link = child.text.strip()
            elif cname in ("pubdate", "date", "published") and child.text and not published:
                published = child.text.strip()
            elif cname in ("description", "encoded", "summary") and child.text and not summary:
                summary = child.text.strip()
        items.append(
            {
                "title": title,
                "link": link,
                "published": published,
                "summary": summary,
            }
        )
        if len(items) >= limit:
            break

    return items


class MarketsNewsConnector:
    """Async connector for crypto, forex, stocks, tech news, and RSS feeds."""

    BINANCE_24HR_URL = "https://data-api.binance.vision/api/v3/ticker/24hr"
    COINGECKO_PRICE_URL = "https://api.coingecko.com/api/v3/simple/price"
    COINGECKO_TRENDING_URL = "https://api.coingecko.com/api/v3/search/trending"
    FRANKFURTER_URL = "https://api.frankfurter.dev/v1/latest"
    OPEN_ER_API_URL = "https://open.er-api.com/v6/latest"
    FINNHUB_QUOTE_URL = "https://finnhub.io/api/v1/quote"
    YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart"
    HN_ALGOLIA_URL = "https://hn.algolia.com/api/v1/search"
    DEVTO_ARTICLES_URL = "https://dev.to/api/articles"
    SPACEFLIGHT_NEWS_URL = "https://api.spaceflightnewsapi.net/v4/articles/"
    GITHUB_RELEASES_URL = "https://api.github.com/repos"

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(
            timeout=15.0,
            follow_redirects=True,
        )

    async def __aenter__(self) -> "MarketsNewsConnector":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying HTTP client if owned by this connector."""
        if self._owns_client:
            await self._client.aclose()

    async def get_crypto_price(self, symbol_or_id: str = "BTCUSDT") -> dict[str, Any]:
        """Fetch current crypto price from Binance (pairs) or CoinGecko (coin IDs)."""
        cleaned = symbol_or_id.strip()
        if not cleaned:
            raise ValueError("symbol_or_id must not be empty.")

        if _is_binance_pair(cleaned):
            symbol = cleaned.upper()
            resp = await self._client.get(
                self.BINANCE_24HR_URL,
                params={"symbol": symbol},
            )
            resp.raise_for_status()
            data = resp.json()
            return {
                "source": "binance",
                "symbol": data.get("symbol", symbol),
                "price": float(data["lastPrice"]),
                "change_24h_pct": float(data["priceChangePercent"])
                if data.get("priceChangePercent") is not None
                else None,
                "high_24h": float(data["highPrice"])
                if data.get("highPrice") is not None
                else None,
                "low_24h": float(data["lowPrice"])
                if data.get("lowPrice") is not None
                else None,
                "volume_24h": float(data["volume"])
                if data.get("volume") is not None
                else None,
                "currency": "USDT" if symbol.endswith("USDT") else None,
            }

        coin_id = cleaned.lower()
        resp = await self._client.get(
            self.COINGECKO_PRICE_URL,
            params={
                "ids": coin_id,
                "vs_currencies": "usd",
                "include_24hr_change": "true",
            },
        )
        resp.raise_for_status()
        data = resp.json()
        entry = data.get(coin_id)
        if not isinstance(entry, dict) or "usd" not in entry:
            raise ValueError(f"CoinGecko returned no USD price for '{coin_id}'.")
        return {
            "source": "coingecko",
            "id": coin_id,
            "symbol": coin_id.upper(),
            "price": float(entry["usd"]),
            "change_24h_pct": float(entry["usd_24h_change"])
            if entry.get("usd_24h_change") is not None
            else None,
            "currency": "USD",
        }

    async def get_trending_crypto(self) -> list[dict[str, Any]]:
        """Fetch trending cryptocurrencies from CoinGecko."""
        resp = await self._client.get(self.COINGECKO_TRENDING_URL)
        resp.raise_for_status()
        data = resp.json()
        coins = data.get("coins") or []
        results: list[dict[str, Any]] = []
        for entry in coins:
            item = entry.get("item") if isinstance(entry, dict) else None
            if not isinstance(item, dict):
                continue
            results.append(
                {
                    "id": item.get("id", ""),
                    "name": item.get("name", ""),
                    "symbol": item.get("symbol", ""),
                    "market_cap_rank": item.get("market_cap_rank"),
                    "score": item.get("score"),
                    "price_btc": item.get("price_btc"),
                }
            )
        return results

    async def get_forex_rates(
        self,
        base: str = "USD",
        symbols: list[str] | None = None,
    ) -> dict[str, Any]:
        """Fetch latest forex exchange rates via Frankfurter with open.er-api fallback."""
        base_upper = base.strip().upper() or "USD"
        clean_symbols = (
            [s.strip().upper() for s in symbols if s.strip()] if symbols else None
        )

        params: dict[str, str] = {"base": base_upper}
        if clean_symbols:
            params["symbols"] = ",".join(clean_symbols)

        try:
            resp = await self._client.get(self.FRANKFURTER_URL, params=params)
            resp.raise_for_status()
            data = resp.json()
            rates = data.get("rates")
            if not isinstance(rates, dict):
                raise ValueError("Missing 'rates' in Frankfurter response.")
            return {
                "source": "frankfurter",
                "base": data.get("base", base_upper),
                "date": data.get("date", ""),
                "rates": {k: float(v) for k, v in rates.items()},
            }
        except (httpx.HTTPError, ValueError) as exc:
            logger.debug("Frankfurter failed (%s); falling back to open.er-api.", exc)

        fallback_resp = await self._client.get(f"{self.OPEN_ER_API_URL}/{base_upper}")
        fallback_resp.raise_for_status()
        fb_data = fallback_resp.json()
        raw_rates = fb_data.get("rates") or {}
        if clean_symbols:
            filtered = {
                sym: float(raw_rates[sym])
                for sym in clean_symbols
                if sym in raw_rates
            }
        else:
            filtered = {k: float(v) for k, v in raw_rates.items()}

        return {
            "source": "open_er_api",
            "base": fb_data.get("base_code", base_upper),
            "date": fb_data.get("time_last_update_utc", ""),
            "rates": filtered,
        }

    async def get_stock_quote(self, symbol: str = "AAPL") -> dict[str, Any]:
        """Fetch latest stock quote via Finnhub (if key set) or Yahoo Finance chart JSON."""
        sym = symbol.strip().upper()
        if not sym:
            raise ValueError("Stock symbol must not be empty.")

        finnhub_key = getattr(self.settings, "finnhub_api_key", "") or os.getenv(
            "FINNHUB_API_KEY", ""
        )
        if finnhub_key:
            resp = await self._client.get(
                self.FINNHUB_QUOTE_URL,
                params={"symbol": sym, "token": finnhub_key},
            )
            resp.raise_for_status()
            data = resp.json()
            if data.get("c") is None:
                raise ValueError(f"Finnhub returned no quote for '{sym}'.")
            return {
                "source": "finnhub",
                "symbol": sym,
                "price": float(data["c"]),
                "previous_close": float(data["pc"])
                if data.get("pc") is not None
                else None,
                "change": float(data["d"]) if data.get("d") is not None else None,
                "change_pct": float(data["dp"]) if data.get("dp") is not None else None,
                "high": float(data["h"]) if data.get("h") is not None else None,
                "low": float(data["l"]) if data.get("l") is not None else None,
                "currency": "USD",
            }

        resp = await self._client.get(
            f"{self.YAHOO_CHART_URL}/{sym}",
            params={"interval": "1d", "range": "1d"},
            headers={"User-Agent": _BROWSER_USER_AGENT},
        )
        resp.raise_for_status()
        payload = resp.json()
        results = (payload.get("chart") or {}).get("result") or []
        if not results:
            raise ValueError(f"Yahoo Finance returned no chart data for '{sym}'.")
        meta = results[0].get("meta") or {}
        price = meta.get("regularMarketPrice")
        if price is None:
            raise ValueError(f"Yahoo Finance missing regularMarketPrice for '{sym}'.")

        prev_close = meta.get("chartPreviousClose")
        if prev_close is None:
            prev_close = meta.get("previousClose")

        change = None
        change_pct = None
        if prev_close is not None and float(prev_close) != 0.0:
            change = float(price) - float(prev_close)
            change_pct = (change / float(prev_close)) * 100.0

        return {
            "source": "yahoo",
            "symbol": meta.get("symbol", sym),
            "price": float(price),
            "previous_close": float(prev_close) if prev_close is not None else None,
            "change": round(change, 4) if change is not None else None,
            "change_pct": round(change_pct, 4) if change_pct is not None else None,
            "currency": meta.get("currency", "USD"),
        }

    async def get_hackernews_frontpage(self, limit: int = 15) -> list[dict[str, Any]]:
        """Fetch Hacker News frontpage stories via Algolia HN API."""
        resp = await self._client.get(
            self.HN_ALGOLIA_URL,
            params={"tags": "front_page", "hitsPerPage": limit},
        )
        resp.raise_for_status()
        hits = resp.json().get("hits") or []
        stories: list[dict[str, Any]] = []
        for hit in hits[:limit]:
            obj_id = hit.get("objectID", "")
            stories.append(
                {
                    "id": obj_id,
                    "title": hit.get("title") or "",
                    "url": hit.get("url")
                    or f"https://news.ycombinator.com/item?id={obj_id}",
                    "author": hit.get("author") or "",
                    "points": hit.get("points") or 0,
                    "num_comments": hit.get("num_comments") or 0,
                    "created_at": hit.get("created_at") or "",
                }
            )
        return stories

    async def get_devto_articles(
        self,
        tag: str | None = None,
        limit: int = 10,
    ) -> list[dict[str, Any]]:
        """Fetch recent articles from Dev.to."""
        params: dict[str, Any] = {"per_page": limit}
        if tag and tag.strip():
            params["tag"] = tag.strip()

        resp = await self._client.get(self.DEVTO_ARTICLES_URL, params=params)
        resp.raise_for_status()
        raw_articles = resp.json()
        articles: list[dict[str, Any]] = []
        for item in raw_articles[:limit]:
            user = item.get("user") or {}
            articles.append(
                {
                    "id": item.get("id"),
                    "title": item.get("title") or "",
                    "url": item.get("url") or "",
                    "author": user.get("username", ""),
                    "tags": item.get("tag_list") or [],
                    "reactions": item.get("positive_reactions_count") or 0,
                    "published_at": item.get("published_at") or "",
                }
            )
        return articles

    async def get_spaceflight_news(self, limit: int = 10) -> list[dict[str, Any]]:
        """Fetch latest spaceflight news articles."""
        resp = await self._client.get(
            self.SPACEFLIGHT_NEWS_URL,
            params={"limit": limit},
        )
        resp.raise_for_status()
        results = resp.json().get("results") or []
        articles: list[dict[str, Any]] = []
        for item in results[:limit]:
            articles.append(
                {
                    "id": item.get("id"),
                    "title": item.get("title") or "",
                    "url": item.get("url") or "",
                    "news_site": item.get("news_site") or "",
                    "summary": item.get("summary") or "",
                    "published_at": item.get("published_at") or "",
                }
            )
        return articles

    async def fetch_rss(self, feed_url: str, limit: int = 15) -> list[dict[str, Any]]:
        """Validate URL, fetch RSS/Atom XML, and return parsed feed items."""
        cleaned_url = validate_url(feed_url)
        resp = await self._client.get(
            cleaned_url,
            headers={"User-Agent": _BROWSER_USER_AGENT},
        )
        resp.raise_for_status()
        return _parse_rss_or_atom(resp.text, limit=limit)

    async def fetch_target_value(self, kind: str, target: str) -> str | None:
        """Unified polling helper for PulseWatcher across supported target kinds."""
        normalized_kind = kind.strip().lower()
        cleaned_target = target.strip()
        try:
            if normalized_kind == "crypto":
                data = await self.get_crypto_price(cleaned_target or "BTCUSDT")
                return str(data["price"])

            if normalized_kind == "stock":
                data = await self.get_stock_quote(cleaned_target or "AAPL")
                return str(data["price"])

            if normalized_kind == "forex":
                if "/" in cleaned_target:
                    base, quote = cleaned_target.split("/", 1)
                elif ":" in cleaned_target:
                    base, quote = cleaned_target.split(":", 1)
                else:
                    base, quote = "USD", cleaned_target or "EUR"
                quote_upper = quote.strip().upper()
                data = await self.get_forex_rates(
                    base=base.strip().upper(),
                    symbols=[quote_upper],
                )
                rate = (data.get("rates") or {}).get(quote_upper)
                return str(rate) if rate is not None else None

            if normalized_kind == "hn":
                stories = await self.get_hackernews_frontpage(limit=10)
                titles = [s["title"] for s in stories if s.get("title")]
                return " | ".join(titles) if titles else None

            if normalized_kind == "rss":
                items = await self.fetch_rss(cleaned_target, limit=5)
                titles = [item["title"] for item in items if item.get("title")]
                return " | ".join(titles) if titles else None

            if normalized_kind == "github_release":
                repo = cleaned_target.strip("/")
                if not repo or "/" not in repo:
                    return None
                resp = await self._client.get(
                    f"{self.GITHUB_RELEASES_URL}/{repo}/releases/latest",
                    headers={
                        "Accept": "application/vnd.github+json",
                        "User-Agent": _BROWSER_USER_AGENT,
                    },
                )
                resp.raise_for_status()
                release = resp.json()
                tag_name = (release.get("tag_name") or "").strip()
                name = (release.get("name") or "").strip()
                if tag_name and name and name != tag_name:
                    return f"{tag_name} - {name}"
                return tag_name or name or None

            return None
        except Exception as exc:
            logger.warning(
                "fetch_target_value failed for kind=%s target=%s: %s",
                normalized_kind,
                cleaned_target,
                exc,
            )
            return None
