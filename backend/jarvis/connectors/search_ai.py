"""Search, web reading, academic literature, and Groq transcription connectors."""

from __future__ import annotations

import os
import xml.etree.ElementTree as ET
from typing import Any
from urllib.parse import quote, unquote

import httpx

from jarvis.config import Settings, get_settings, validate_url

DEFAULT_USER_AGENT = "JARVIS/1.0 (contact@jarvis.local)"
_ATOM_NS = {"atom": "http://www.w3.org/2005/Atom"}


def _clean_whitespace(text: str | None) -> str:
    """Collapse internal whitespace and strip leading/trailing spaces."""
    if not text:
        return ""
    return " ".join(text.split())


class SearchKnowledgeConnector:
    """Async connector for web search, Jina Reader, Wikipedia, arXiv, OpenAlex, and Groq STT."""

    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.settings = settings or get_settings()
        self._owns_client = client is None
        self._client = client or httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "SearchKnowledgeConnector":
        return self

    async def __aexit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        """Close the underlying httpx.AsyncClient if owned by this instance."""
        if self._owns_client:
            await self._client.aclose()

    def _get_key(self, env_name: str, attr_name: str | None = None) -> str:
        """Read an API key from settings attribute (if present) or environment."""
        if attr_name:
            val = getattr(self.settings, attr_name, "")
            if isinstance(val, str) and val.strip():
                return val.strip()
        return os.getenv(env_name, "").strip()

    async def web_search(self, query: str, max_results: int = 5) -> dict[str, Any]:
        """Search the web via Tavily, Serper, or DuckDuckGo + Wikipedia fallback."""
        cleaned_query = query.strip()
        if not cleaned_query:
            return {
                "provider": "none",
                "query": query,
                "answer": "",
                "results": [],
                "error": "Query must not be empty.",
            }

        limit = max(1, min(int(max_results), 20))
        tavily_key = self._get_key("TAVILY_API_KEY", "tavily_api_key")
        if tavily_key:
            return await self._search_tavily(cleaned_query, limit, tavily_key)

        serper_key = self._get_key("SERPER_API_KEY", "serper_api_key")
        if serper_key:
            return await self._search_serper(cleaned_query, limit, serper_key)

        return await self._search_ddg_and_wiki(cleaned_query, limit)

    async def _search_tavily(
        self, query: str, max_results: int, api_key: str
    ) -> dict[str, Any]:
        """Execute search against Tavily API."""
        try:
            resp = await self._client.post(
                "https://api.tavily.com/search",
                json={
                    "api_key": api_key,
                    "query": query,
                    "max_results": max_results,
                    "include_answer": True,
                },
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            return {
                "provider": "tavily",
                "query": query,
                "answer": "",
                "results": [],
                "error": str(exc),
            }

        results = [
            {
                "title": item.get("title", ""),
                "url": item.get("url", ""),
                "snippet": item.get("content", ""),
                "score": item.get("score"),
            }
            for item in data.get("results", [])[:max_results]
        ]
        return {
            "provider": "tavily",
            "query": query,
            "answer": data.get("answer") or "",
            "results": results,
        }

    async def _search_serper(
        self, query: str, max_results: int, api_key: str
    ) -> dict[str, Any]:
        """Execute search against Google Serper API."""
        try:
            resp = await self._client.post(
                "https://google.serper.dev/search",
                headers={
                    "X-API-KEY": api_key,
                    "Content-Type": "application/json",
                },
                json={"q": query, "num": max_results},
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            return {
                "provider": "serper",
                "query": query,
                "answer": "",
                "results": [],
                "error": str(exc),
            }

        answer_box = data.get("answerBox") or {}
        answer = answer_box.get("answer") or answer_box.get("snippet") or ""
        results = [
            {
                "title": item.get("title", ""),
                "url": item.get("link", ""),
                "snippet": item.get("snippet", ""),
            }
            for item in data.get("organic", [])[:max_results]
        ]
        return {
            "provider": "serper",
            "query": query,
            "answer": answer,
            "results": results,
        }

    async def _search_ddg_and_wiki(
        self, query: str, max_results: int
    ) -> dict[str, Any]:
        """Fallback search using DuckDuckGo Instant Answer and Wikipedia title search."""
        results: list[dict[str, Any]] = []
        seen_urls: set[str] = set()
        answer = ""

        try:
            resp = await self._client.get(
                "https://api.duckduckgo.com/",
                params={
                    "q": query,
                    "format": "json",
                    "no_html": "1",
                    "skip_disambig": "1",
                },
                headers={"User-Agent": DEFAULT_USER_AGENT},
            )
            resp.raise_for_status()
            data = resp.json()
            abstract_text = (data.get("AbstractText") or "").strip()
            abstract_url = (data.get("AbstractURL") or "").strip()
            heading = (data.get("Heading") or query).strip()
            if abstract_text:
                answer = abstract_text
                if abstract_url:
                    seen_urls.add(unquote(abstract_url))
                    results.append(
                        {
                            "title": heading,
                            "url": abstract_url,
                            "snippet": abstract_text,
                        }
                    )

            for topic in data.get("RelatedTopics", []):
                if len(results) >= max_results:
                    break
                subtopics = topic.get("Topics") if isinstance(topic, dict) else None
                candidates = subtopics if isinstance(subtopics, list) else [topic]
                for item in candidates:
                    if not isinstance(item, dict):
                        continue
                    url = (item.get("FirstURL") or "").strip()
                    text = (item.get("Text") or "").strip()
                    norm_url = unquote(url)
                    if url and text and norm_url not in seen_urls:
                        seen_urls.add(norm_url)
                        results.append(
                            {
                                "title": text.split(" - ", 1)[0][:120],
                                "url": url,
                                "snippet": text,
                            }
                        )
                        if len(results) >= max_results:
                            break
        except httpx.HTTPError:
            pass

        wiki_used = False
        if len(results) < max_results:
            wiki_pages = await self._wikipedia_title_search(
                query, limit=max_results - len(results)
            )
            for page in wiki_pages:
                key = page.get("key") or page.get("title", "").replace(" ", "_")
                if not key:
                    continue
                url = f"https://en.wikipedia.org/wiki/{quote(key, safe='()_-,')}"
                norm_url = unquote(url)
                if norm_url in seen_urls:
                    continue
                seen_urls.add(norm_url)
                wiki_used = True
                results.append(
                    {
                        "title": page.get("title", key),
                        "url": url,
                        "snippet": page.get("excerpt") or page.get("description") or "",
                    }
                )

        provider = "duckduckgo+wikipedia" if wiki_used else "duckduckgo"
        return {
            "provider": provider,
            "query": query,
            "answer": answer,
            "results": results[:max_results],
        }

    async def read_webpage(self, url: str, max_chars: int = 8000) -> dict[str, Any]:
        """Validate URL and fetch clean Markdown via Jina Reader."""
        cleaned_url = validate_url(url)
        headers: dict[str, str] = {
            "Accept": "application/json",
            "User-Agent": DEFAULT_USER_AGENT,
        }
        jina_key = self._get_key("JINA_API_KEY", "jina_api_key")
        if jina_key:
            headers["Authorization"] = f"Bearer {jina_key}"

        try:
            resp = await self._client.get(
                f"https://r.jina.ai/{cleaned_url}",
                headers=headers,
            )
            resp.raise_for_status()
        except httpx.HTTPError as exc:
            return {
                "url": cleaned_url,
                "title": "",
                "content": "",
                "truncated": False,
                "char_count": 0,
                "error": str(exc),
            }

        title = ""
        content = ""
        content_type = resp.headers.get("content-type", "")
        if "application/json" in content_type or resp.text.lstrip().startswith("{"):
            try:
                payload = resp.json()
                data = payload.get("data") if isinstance(payload, dict) else None
                if isinstance(data, dict):
                    title = str(data.get("title") or "")
                    content = str(data.get("content") or "")
                elif isinstance(payload, dict):
                    title = str(payload.get("title") or "")
                    content = str(payload.get("content") or resp.text)
            except ValueError:
                content = resp.text
        else:
            content = resp.text

        limit = max(1, int(max_chars))
        truncated = len(content) > limit
        clipped = content[:limit]
        return {
            "url": cleaned_url,
            "title": title,
            "content": clipped,
            "truncated": truncated,
            "char_count": len(clipped),
        }

    async def _wikipedia_title_search(
        self, query: str, limit: int = 5
    ) -> list[dict[str, Any]]:
        """Query Wikipedia REST title search endpoint."""
        try:
            resp = await self._client.get(
                "https://en.wikipedia.org/w/rest.php/v1/search/title",
                params={"q": query, "limit": max(1, min(limit, 20))},
                headers={"User-Agent": DEFAULT_USER_AGENT},
            )
            resp.raise_for_status()
            data = resp.json()
            pages = data.get("pages", [])
            return pages if isinstance(pages, list) else []
        except httpx.HTTPError:
            return []

    async def wikipedia_summary(self, title_or_query: str) -> dict[str, Any]:
        """Fetch a Wikipedia page summary, falling back to title search on 404."""
        cleaned = title_or_query.strip()
        if not cleaned:
            return {"title": "", "summary": "", "description": "", "url": "", "found": False}

        headers = {"User-Agent": DEFAULT_USER_AGENT}
        slug = quote(cleaned.replace(" ", "_"))
        data: dict[str, Any] | None = None

        try:
            resp = await self._client.get(
                f"https://en.wikipedia.org/api/rest_v1/page/summary/{slug}",
                headers=headers,
            )
            if resp.status_code == 200:
                data = resp.json()
            elif resp.status_code == 404:
                pages = await self._wikipedia_title_search(cleaned, limit=3)
                if pages:
                    top_key = pages[0].get("key") or pages[0].get("title", "").replace(" ", "_")
                    if top_key:
                        resp2 = await self._client.get(
                            f"https://en.wikipedia.org/api/rest_v1/page/summary/{quote(top_key)}",
                            headers=headers,
                        )
                        if resp2.status_code == 200:
                            data = resp2.json()
            else:
                resp.raise_for_status()
        except httpx.HTTPError as exc:
            return {
                "title": cleaned,
                "summary": "",
                "description": "",
                "url": "",
                "found": False,
                "error": str(exc),
            }

        if not data:
            return {
                "title": cleaned,
                "summary": "",
                "description": "",
                "url": "",
                "found": False,
            }

        page_url = (
            data.get("content_urls", {}).get("desktop", {}).get("page", "")
            if isinstance(data.get("content_urls"), dict)
            else ""
        )
        return {
            "title": data.get("title", cleaned),
            "summary": data.get("extract", ""),
            "description": data.get("description", ""),
            "url": page_url,
            "found": True,
        }

    async def search_arxiv(
        self, query: str, max_results: int = 5
    ) -> list[dict[str, Any]]:
        """Search arXiv Atom API and parse matching papers."""
        cleaned = query.strip()
        if not cleaned:
            return []

        limit = max(1, min(int(max_results), 50))
        search_expr = (
            cleaned
            if ":" in cleaned.split(" ", 1)[0]
            else f"all:{cleaned}"
        )
        try:
            resp = await self._client.get(
                "https://export.arxiv.org/api/query",
                params={"search_query": search_expr, "start": 0, "max_results": limit},
                headers={"User-Agent": DEFAULT_USER_AGENT},
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            return []

        try:
            root = ET.fromstring(resp.text)
        except ET.ParseError:
            return []

        results: list[dict[str, Any]] = []
        for entry in root.findall("atom:entry", _ATOM_NS)[:limit]:
            entry_id = _clean_whitespace(entry.findtext("atom:id", default="", namespaces=_ATOM_NS))
            title = _clean_whitespace(entry.findtext("atom:title", default="", namespaces=_ATOM_NS))
            summary = _clean_whitespace(entry.findtext("atom:summary", default="", namespaces=_ATOM_NS))
            published = _clean_whitespace(entry.findtext("atom:published", default="", namespaces=_ATOM_NS))
            authors = [
                _clean_whitespace(a.findtext("atom:name", default="", namespaces=_ATOM_NS))
                for a in entry.findall("atom:author", _ATOM_NS)
            ]
            authors = [a for a in authors if a]

            pdf_url = ""
            alt_url = entry_id
            for link in entry.findall("atom:link", _ATOM_NS):
                href = link.attrib.get("href", "")
                if link.attrib.get("title") == "pdf" and href:
                    pdf_url = href
                elif link.attrib.get("rel") == "alternate" and href:
                    alt_url = href

            results.append(
                {
                    "id": entry_id,
                    "title": title,
                    "summary": summary,
                    "published": published,
                    "authors": authors,
                    "url": alt_url,
                    "pdf_url": pdf_url,
                }
            )
        return results

    async def search_openalex(
        self, query: str, max_results: int = 5
    ) -> list[dict[str, Any]]:
        """Search OpenAlex works endpoint and return normalized paper records."""
        cleaned = query.strip()
        if not cleaned:
            return []

        limit = max(1, min(int(max_results), 50))
        try:
            resp = await self._client.get(
                "https://api.openalex.org/works",
                params={"search": cleaned, "per-page": limit},
                headers={"User-Agent": DEFAULT_USER_AGENT},
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError:
            return []

        results: list[dict[str, Any]] = []
        for work in data.get("results", [])[:limit]:
            primary_loc = work.get("primary_location") or {}
            authors = [
                a.get("author", {}).get("display_name", "")
                for a in work.get("authorships", [])
                if isinstance(a, dict)
            ]
            authors = [name for name in authors if name]
            results.append(
                {
                    "id": work.get("id", ""),
                    "title": work.get("display_name") or work.get("title") or "",
                    "publication_year": work.get("publication_year"),
                    "cited_by_count": work.get("cited_by_count", 0),
                    "doi": work.get("doi") or "",
                    "url": primary_loc.get("landing_page_url")
                    or work.get("doi")
                    or work.get("id")
                    or "",
                    "authors": authors,
                }
            )
        return results

    async def transcribe_groq(
        self, audio_bytes: bytes, filename: str = "audio.wav"
    ) -> dict[str, Any]:
        """Transcribe audio bytes via Groq whisper-large-v3-turbo when GROQ_API_KEY is set."""
        groq_key = self._get_key("GROQ_API_KEY", "groq_api_key")
        if not groq_key:
            return {
                "text": "",
                "model": "whisper-large-v3-turbo",
                "provider": "groq",
                "error": "GROQ_API_KEY is not set.",
            }
        if not audio_bytes:
            return {
                "text": "",
                "model": "whisper-large-v3-turbo",
                "provider": "groq",
                "error": "Audio bytes must not be empty.",
            }

        try:
            resp = await self._client.post(
                "https://api.groq.com/openai/v1/audio/transcriptions",
                headers={"Authorization": f"Bearer {groq_key}"},
                files={"file": (filename, audio_bytes, "audio/wav")},
                data={"model": "whisper-large-v3-turbo"},
            )
            resp.raise_for_status()
            data = resp.json()
        except httpx.HTTPError as exc:
            return {
                "text": "",
                "model": "whisper-large-v3-turbo",
                "provider": "groq",
                "error": str(exc),
            }

        return {
            "text": data.get("text", ""),
            "model": "whisper-large-v3-turbo",
            "provider": "groq",
        }
