"""Unit tests for SearchKnowledgeConnector using httpx.MockTransport."""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

BACKEND_ROOT = Path(__file__).resolve().parent.parent
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from jarvis.config import Settings
from jarvis.connectors.search_ai import DEFAULT_USER_AGENT, SearchKnowledgeConnector


def test_web_search_tavily(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "tvly-test-key")
    monkeypatch.delenv("SERPER_API_KEY", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://api.tavily.com/search"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["api_key"] == "tvly-test-key"
        assert payload["query"] == "quantum computing"
        assert payload["max_results"] == 2
        return httpx.Response(
            200,
            json={
                "answer": "Quantum computing uses qubits.",
                "results": [
                    {
                        "title": "Qubit Overview",
                        "url": "https://example.com/qubit",
                        "content": "A qubit is a two-state quantum system.",
                        "score": 0.98,
                    },
                    {
                        "title": "Quantum Gates",
                        "url": "https://example.com/gates",
                        "content": "Quantum gates manipulate qubits.",
                        "score": 0.91,
                    },
                ],
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            res = await conn.web_search("quantum computing", max_results=2)
            assert res["provider"] == "tavily"
            assert res["answer"] == "Quantum computing uses qubits."
            assert len(res["results"]) == 2
            assert res["results"][0]["url"] == "https://example.com/qubit"

    asyncio.run(_run())


def test_web_search_serper(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.setenv("SERPER_API_KEY", "serper-test-key")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert str(request.url) == "https://google.serper.dev/search"
        assert request.headers["X-API-KEY"] == "serper-test-key"
        payload = json.loads(request.content.decode("utf-8"))
        assert payload == {"q": "fastapi docs", "num": 3}
        return httpx.Response(
            200,
            json={
                "answerBox": {"snippet": "FastAPI is a modern Python web framework."},
                "organic": [
                    {
                        "title": "FastAPI",
                        "link": "https://fastapi.tiangolo.com/",
                        "snippet": "FastAPI framework, high performance.",
                    }
                ],
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            res = await conn.web_search("fastapi docs", max_results=3)
            assert res["provider"] == "serper"
            assert "FastAPI" in res["answer"]
            assert res["results"][0]["url"] == "https://fastapi.tiangolo.com/"

    asyncio.run(_run())


def test_web_search_ddg_and_wikipedia_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("SERPER_API_KEY", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if url.startswith("https://api.duckduckgo.com/"):
            return httpx.Response(
                200,
                json={
                    "Heading": "Python",
                    "AbstractText": "Python is a high-level programming language.",
                    "AbstractURL": "https://en.wikipedia.org/wiki/Python_(programming_language)",
                    "RelatedTopics": [],
                },
            )
        if url.startswith("https://en.wikipedia.org/w/rest.php/v1/search/title"):
            assert request.headers["User-Agent"] == DEFAULT_USER_AGENT
            return httpx.Response(
                200,
                json={
                    "pages": [
                        {
                            "key": "Python_(programming_language)",
                            "title": "Python (programming language)",
                            "description": "General-purpose programming language",
                        },
                        {
                            "key": "CPython",
                            "title": "CPython",
                            "description": "Reference implementation of Python",
                        },
                    ]
                },
            )
        raise AssertionError(f"Unexpected URL: {url}")

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            res = await conn.web_search("Python", max_results=3)
            assert res["provider"] == "duckduckgo+wikipedia"
            assert res["answer"] == "Python is a high-level programming language."
            urls = [item["url"] for item in res["results"]]
            assert "https://en.wikipedia.org/wiki/Python_(programming_language)" in urls
            assert "https://en.wikipedia.org/wiki/CPython" in urls
            assert len(res["results"]) == 2

    asyncio.run(_run())


def test_read_webpage_jina_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("JINA_API_KEY", "jina-secret")

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://r.jina.ai/https://example.com/article"
        assert request.headers["Accept"] == "application/json"
        assert request.headers["Authorization"] == "Bearer jina-secret"
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {
                    "title": "Example Article",
                    "url": "https://example.com/article",
                    "content": "A" * 50,
                },
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            res = await conn.read_webpage("https://example.com/article", max_chars=20)
            assert res["title"] == "Example Article"
            assert res["truncated"] is True
            assert res["char_count"] == 20
            assert res["content"] == "A" * 20

            with pytest.raises(ValueError):
                await conn.read_webpage("file:///etc/passwd")

            with pytest.raises(ValueError):
                await conn.read_webpage("http://169.254.169.254/latest/meta-data/")

    asyncio.run(_run())


def test_wikipedia_summary_direct_and_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["User-Agent"] == DEFAULT_USER_AGENT
        url = str(request.url)
        if url.endswith("/api/rest_v1/page/summary/Alan_Turing"):
            return httpx.Response(
                200,
                json={
                    "title": "Alan Turing",
                    "extract": "Alan Mathison Turing was an English mathematician.",
                    "description": "English mathematician and computer scientist",
                    "content_urls": {
                        "desktop": {"page": "https://en.wikipedia.org/wiki/Alan_Turing"}
                    },
                },
            )
        if url.endswith("/api/rest_v1/page/summary/turing_machin"):
            return httpx.Response(404, json={"title": "Not found."})
        if url.startswith("https://en.wikipedia.org/w/rest.php/v1/search/title"):
            return httpx.Response(
                200,
                json={"pages": [{"key": "Turing_machine", "title": "Turing machine"}]},
            )
        if url.endswith("/api/rest_v1/page/summary/Turing_machine"):
            return httpx.Response(
                200,
                json={
                    "title": "Turing machine",
                    "extract": "A Turing machine is a mathematical model of computation.",
                    "description": "Theoretical computing device",
                    "content_urls": {
                        "desktop": {"page": "https://en.wikipedia.org/wiki/Turing_machine"}
                    },
                },
            )
        raise AssertionError(f"Unexpected URL: {url}")

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            direct = await conn.wikipedia_summary("Alan Turing")
            assert direct["found"] is True
            assert direct["title"] == "Alan Turing"

            fallback = await conn.wikipedia_summary("turing machin")
            assert fallback["found"] is True
            assert fallback["title"] == "Turing machine"
            assert "mathematical model" in fallback["summary"]

    asyncio.run(_run())


def test_search_arxiv_atom_xml() -> None:
    atom_xml = """<?xml version="1.0" encoding="UTF-8"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>http://arxiv.org/abs/1706.03762v7</id>
        <published>2017-06-12T17:57:34Z</published>
        <title>Attention Is All
          You Need</title>
        <summary>We propose a new simple network architecture, the Transformer.</summary>
        <author><name>Ashish Vaswani</name></author>
        <author><name>Noam Shazeer</name></author>
        <link href="http://arxiv.org/abs/1706.03762v7" rel="alternate" type="text/html"/>
        <link title="pdf" href="http://arxiv.org/pdf/1706.03762v7" rel="related" type="application/pdf"/>
      </entry>
    </feed>"""

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://export.arxiv.org/api/query")
        return httpx.Response(200, text=atom_xml)

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            papers = await conn.search_arxiv("transformer", max_results=3)
            assert len(papers) == 1
            paper = papers[0]
            assert paper["title"] == "Attention Is All You Need"
            assert paper["authors"] == ["Ashish Vaswani", "Noam Shazeer"]
            assert paper["pdf_url"] == "http://arxiv.org/pdf/1706.03762v7"

    asyncio.run(_run())


def test_search_openalex() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith("https://api.openalex.org/works")
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "id": "https://openalex.org/W2741809807",
                        "display_name": "Deep Residual Learning for Image Recognition",
                        "publication_year": 2016,
                        "cited_by_count": 200000,
                        "doi": "https://doi.org/10.1109/CVPR.2016.90",
                        "primary_location": {
                            "landing_page_url": "https://ieeexplore.ieee.org/document/7780459"
                        },
                        "authorships": [
                            {"author": {"display_name": "Kaiming He"}},
                            {"author": {"display_name": "Xiangyu Zhang"}},
                        ],
                    }
                ]
            },
        )

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            works = await conn.search_openalex("ResNet", max_results=2)
            assert len(works) == 1
            assert works[0]["title"] == "Deep Residual Learning for Image Recognition"
            assert works[0]["publication_year"] == 2016
            assert works[0]["authors"] == ["Kaiming He", "Xiangyu Zhang"]

    asyncio.run(_run())


def test_transcribe_groq_and_aclose(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://api.groq.com/openai/v1/audio/transcriptions"
        assert request.headers["Authorization"] == "Bearer groq-test-key"
        body = request.content
        assert b"whisper-large-v3-turbo" in body
        assert b"audio.wav" in body
        return httpx.Response(200, json={"text": "Hello Jarvis"})

    async def _run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
            conn = SearchKnowledgeConnector(settings=Settings(), client=client)
            missing = await conn.transcribe_groq(b"RIFF....")
            assert "error" in missing
            assert missing["text"] == ""

            monkeypatch.setenv("GROQ_API_KEY", "groq-test-key")
            ok = await conn.transcribe_groq(b"RIFF....", filename="audio.wav")
            assert ok["text"] == "Hello Jarvis"
            assert ok["model"] == "whisper-large-v3-turbo"
            await conn.aclose()
            assert not client.is_closed

        owned_conn = SearchKnowledgeConnector(settings=Settings())
        assert not owned_conn._client.is_closed
        await owned_conn.aclose()
        assert owned_conn._client.is_closed

    asyncio.run(_run())
