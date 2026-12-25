import { NextRequest, NextResponse } from "next/server";

export interface SearchResultItem {
  title: string;
  url: string;
  snippet: string;
  source: string;
}

interface SearchResponsePayload {
  query: string;
  results: SearchResultItem[];
  provider: string;
}

const CACHE_TTL_MS = 5 * 60 * 1000;
const MAX_CACHE_ENTRIES = 100;
const CACHE_HEADERS = { "Cache-Control": "private, max-age=120" };

const searchCache = new Map<
  string,
  { data: SearchResponsePayload; expiresAt: number }
>();

function getCached(key: string): SearchResponsePayload | null {
  const entry = searchCache.get(key);
  if (!entry) return null;
  if (entry.expiresAt <= Date.now()) {
    searchCache.delete(key);
    return null;
  }
  // Refresh insertion order for lightweight LRU eviction
  searchCache.delete(key);
  searchCache.set(key, entry);
  return entry.data;
}

function setCached(key: string, data: SearchResponsePayload): void {
  if (searchCache.size >= MAX_CACHE_ENTRIES) {
    const oldestKey = searchCache.keys().next().value;
    if (oldestKey !== undefined) {
      searchCache.delete(oldestKey);
    }
  }
  searchCache.set(key, { data, expiresAt: Date.now() + CACHE_TTL_MS });
}

function stripHtml(text: string): string {
  return text
    .replace(/<[^>]*>/g, "")
    .replace(/&quot;/g, '"')
    .replace(/&#0?39;/g, "'")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&nbsp;/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}

async function searchDuckDuckGo(query: string): Promise<SearchResultItem[]> {
  try {
    const url = `https://api.duckduckgo.com/?q=${encodeURIComponent(
      query
    )}&format=json&no_html=1&skip_disambig=1`;
    const res = await fetch(url, {
      headers: { "User-Agent": "JARVIS-Assistant/1.0" },
      signal: AbortSignal.timeout(2200),
      next: { revalidate: 300 },
    });
    if (!res.ok) return [];

    const data = await res.json();
    const results: SearchResultItem[] = [];

    if (data.AbstractText && data.AbstractURL) {
      results.push({
        title: data.Heading || query,
        url: data.AbstractURL,
        snippet: stripHtml(data.AbstractText),
        source: data.AbstractSource || "DuckDuckGo",
      });
    }

    if (Array.isArray(data.RelatedTopics)) {
      for (const topic of data.RelatedTopics) {
        if (results.length >= 5) break;
        if (topic?.Text && topic?.FirstURL) {
          results.push({
            title: stripHtml(topic.Text).split(" - ")[0].slice(0, 72),
            url: topic.FirstURL,
            snippet: stripHtml(topic.Text),
            source: "DuckDuckGo",
          });
        } else if (Array.isArray(topic?.Topics)) {
          for (const sub of topic.Topics) {
            if (results.length >= 5) break;
            if (sub?.Text && sub?.FirstURL) {
              results.push({
                title: stripHtml(sub.Text).split(" - ")[0].slice(0, 72),
                url: sub.FirstURL,
                snippet: stripHtml(sub.Text),
                source: "DuckDuckGo",
              });
            }
          }
        }
      }
    }

    return results;
  } catch {
    return [];
  }
}

async function searchWikipedia(query: string): Promise<SearchResultItem[]> {
  try {
    const url = `https://en.wikipedia.org/w/api.php?action=query&list=search&srsearch=${encodeURIComponent(
      query
    )}&format=json&srlimit=4&origin=*`;
    const res = await fetch(url, {
      headers: { "User-Agent": "JARVIS-Assistant/1.0" },
      signal: AbortSignal.timeout(2200),
      next: { revalidate: 300 },
    });
    if (!res.ok) return [];

    const data = await res.json();
    const items = data?.query?.search;
    if (!Array.isArray(items)) return [];

    return items.map(
      (item: { title: string; snippet?: string; pageid: number }) => ({
        title: item.title,
        url: `https://en.wikipedia.org/?curid=${item.pageid}`,
        snippet: stripHtml(item.snippet || ""),
        source: "Wikipedia",
      })
    );
  } catch {
    return [];
  }
}

async function searchTavily(query: string): Promise<SearchResultItem[] | null> {
  const apiKey = process.env.TAVILY_API_KEY;
  if (!apiKey) return null;

  try {
    const res = await fetch("https://api.tavily.com/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal: AbortSignal.timeout(3500),
      body: JSON.stringify({
        api_key: apiKey,
        query,
        search_depth: "basic",
        max_results: 5,
      }),
    });
    if (!res.ok) return null;
    const data = await res.json();
    if (!Array.isArray(data?.results)) return null;

    return data.results.map(
      (item: { title: string; url: string; content: string }) => ({
        title: item.title,
        url: item.url,
        snippet: item.content,
        source: "Tavily",
      })
    );
  } catch {
    return null;
  }
}

async function searchBrave(query: string): Promise<SearchResultItem[] | null> {
  const apiKey = process.env.BRAVE_SEARCH_API_KEY;
  if (!apiKey) return null;

  try {
    const url = `https://api.search.brave.com/res/v1/web/search?q=${encodeURIComponent(
      query
    )}&count=5`;
    const res = await fetch(url, {
      headers: {
        Accept: "application/json",
        "X-Subscription-Token": apiKey,
      },
      signal: AbortSignal.timeout(3500),
    });
    if (!res.ok) return null;
    const data = await res.json();
    const items = data?.web?.results;
    if (!Array.isArray(items)) return null;

    return items.map(
      (item: { title: string; url: string; description?: string }) => ({
        title: item.title,
        url: item.url,
        snippet: stripHtml(item.description || ""),
        source: "Brave",
      })
    );
  } catch {
    return null;
  }
}

export async function GET(request: NextRequest) {
  const query = request.nextUrl.searchParams.get("q")?.trim() || "";
  if (!query) {
    return NextResponse.json(
      { results: [], query: "" },
      { headers: CACHE_HEADERS }
    );
  }

  const cacheKey = query.toLowerCase();
  const cached = getCached(cacheKey);
  if (cached) {
    return NextResponse.json(
      { ...cached, query },
      { headers: CACHE_HEADERS }
    );
  }

  // Upgrade path: if API keys are configured in .env.local, use them first
  const tavily = await searchTavily(query);
  if (tavily && tavily.length > 0) {
    const payload: SearchResponsePayload = {
      query,
      results: tavily,
      provider: "tavily",
    };
    setCached(cacheKey, payload);
    return NextResponse.json(payload, { headers: CACHE_HEADERS });
  }

  const brave = await searchBrave(query);
  if (brave && brave.length > 0) {
    const payload: SearchResponsePayload = {
      query,
      results: brave,
      provider: "brave",
    };
    setCached(cacheKey, payload);
    return NextResponse.json(payload, { headers: CACHE_HEADERS });
  }

  // Zero-key built-in web search: DuckDuckGo + Wikipedia in parallel with tight timeouts
  const [ddg, wiki] = await Promise.all([
    searchDuckDuckGo(query),
    searchWikipedia(query),
  ]);

  const seen = new Set<string>();
  const combined: SearchResultItem[] = [];
  for (const item of [...ddg, ...wiki]) {
    const key = item.url.toLowerCase();
    if (!seen.has(key)) {
      seen.add(key);
      combined.push(item);
    }
    if (combined.length >= 6) break;
  }

  const payload: SearchResponsePayload = {
    query,
    results: combined,
    provider: "duckduckgo+wikipedia",
  };
  if (combined.length > 0) {
    setCached(cacheKey, payload);
  }

  return NextResponse.json(payload, { headers: CACHE_HEADERS });
}
