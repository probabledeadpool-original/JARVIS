"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Bell,
  Cloud,
  ExternalLink,
  Globe,
  Loader2,
  Newspaper,
  Plug,
  RefreshCw,
  Search,
  Send,
  TrendingUp,
} from "lucide-react";
import { jarvisApi } from "@/lib/jarvis/backend-client";

export interface ConnectorsPanelProps {
  connected?: boolean;
}

type NewsSource = "hn" | "devto" | "spaceflight";

const NEWS_TABS: Array<{ id: NewsSource; label: string }> = [
  { id: "hn", label: "Hacker News" },
  { id: "devto", label: "Dev.to" },
  { id: "spaceflight", label: "Spaceflight" },
];

const CARD_CLASS = "rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4";
const INPUT_CLASS =
  "rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25";
const PRIMARY_BTN_CLASS =
  "rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35";
const SECONDARY_BTN_CLASS =
  "rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white";
const PRE_CLASS =
  "jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300";

function formatJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function getStringField(
  obj: Record<string, unknown>,
  keys: string[]
): string | null {
  for (const key of keys) {
    const val = obj[key];
    if (typeof val === "string" && val.trim().length > 0) {
      return val;
    }
  }
  return null;
}

function extractSearchResults(
  data: Record<string, unknown> | null
): Array<Record<string, unknown>> {
  if (!data) return [];
  const candidate = data.results ?? data.items ?? data.data;
  if (!Array.isArray(candidate)) return [];
  return candidate.filter(
    (entry): entry is Record<string, unknown> =>
      typeof entry === "object" && entry !== null && !Array.isArray(entry)
  );
}

export function ConnectorsPanel({ connected = false }: ConnectorsPanelProps) {
  // Connector status
  const [statusData, setStatusData] = useState<Record<string, unknown> | null>(
    null
  );
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);

  // Weather
  const [city, setCity] = useState("Pilani");
  const [weatherData, setWeatherData] = useState<Record<string, unknown> | null>(
    null
  );
  const [weatherLoading, setWeatherLoading] = useState(false);
  const [weatherError, setWeatherError] = useState<string | null>(null);

  // Web search
  const [searchQuery, setSearchQuery] = useState("");
  const [searchData, setSearchData] = useState<Record<string, unknown> | null>(
    null
  );
  const [searchLoading, setSearchLoading] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);

  // News feeds
  const [newsSource, setNewsSource] = useState<NewsSource>("hn");
  const [newsItems, setNewsItems] = useState<Array<Record<string, unknown>>>([]);
  const [newsLoading, setNewsLoading] = useState(false);
  const [newsError, setNewsError] = useState<string | null>(null);

  // Markets
  const [cryptoSymbol, setCryptoSymbol] = useState("BTCUSDT");
  const [cryptoData, setCryptoData] = useState<Record<string, unknown> | null>(
    null
  );
  const [cryptoLoading, setCryptoLoading] = useState(false);
  const [cryptoError, setCryptoError] = useState<string | null>(null);

  const [stockSymbol, setStockSymbol] = useState("AAPL");
  const [stockData, setStockData] = useState<Record<string, unknown> | null>(
    null
  );
  const [stockLoading, setStockLoading] = useState(false);
  const [stockError, setStockError] = useState<string | null>(null);

  const [forexBase, setForexBase] = useState("USD");
  const [forexSymbols, setForexSymbols] = useState("EUR,INR");
  const [forexData, setForexData] = useState<Record<string, unknown> | null>(
    null
  );
  const [forexLoading, setForexLoading] = useState(false);
  const [forexError, setForexError] = useState<string | null>(null);

  // Phone push (ntfy.sh)
  const [ntfyTopic, setNtfyTopic] = useState("");
  const [ntfyTitle, setNtfyTitle] = useState("");
  const [ntfyMessage, setNtfyMessage] = useState("");
  const [ntfyPriority, setNtfyPriority] = useState(3);
  const [ntfyData, setNtfyData] = useState<Record<string, unknown> | null>(null);
  const [ntfyLoading, setNtfyLoading] = useState(false);
  const [ntfyError, setNtfyError] = useState<string | null>(null);

  const fetchStatus = useCallback(async () => {
    setStatusLoading(true);
    setStatusError(null);
    const res = await jarvisApi.connectorsStatus();
    if (res.ok && res.data) {
      setStatusData(res.data);
    } else {
      setStatusData(null);
      setStatusError(res.error || "Failed to load connector status");
    }
    setStatusLoading(false);
  }, []);

  const fetchWeather = useCallback(async (targetCity: string) => {
    const trimmed = targetCity.trim();
    if (!trimmed) {
      setWeatherError("Enter a city name");
      return;
    }
    setWeatherLoading(true);
    setWeatherError(null);
    const res = await jarvisApi.weather(trimmed);
    if (res.ok && res.data) {
      setWeatherData(res.data);
    } else {
      setWeatherData(null);
      setWeatherError(res.error || "Failed to fetch weather");
    }
    setWeatherLoading(false);
  }, []);

  const fetchSearch = useCallback(async (q: string) => {
    const trimmed = q.trim();
    if (!trimmed) {
      setSearchError("Enter a search query");
      return;
    }
    setSearchLoading(true);
    setSearchError(null);
    const res = await jarvisApi.connectorSearch(trimmed);
    if (res.ok && res.data) {
      setSearchData(res.data);
    } else {
      setSearchData(null);
      setSearchError(res.error || "Failed to run connector search");
    }
    setSearchLoading(false);
  }, []);

  const fetchNews = useCallback(async (source: NewsSource) => {
    setNewsLoading(true);
    setNewsError(null);
    const res = await jarvisApi.news(source, 10);
    if (res.ok && res.data) {
      setNewsItems(Array.isArray(res.data.items) ? res.data.items : []);
    } else {
      setNewsItems([]);
      setNewsError(res.error || "Failed to load news feed");
    }
    setNewsLoading(false);
  }, []);

  const fetchCrypto = useCallback(async (symbol: string) => {
    const trimmed = symbol.trim().toUpperCase();
    if (!trimmed) {
      setCryptoError("Enter a crypto symbol");
      return;
    }
    setCryptoLoading(true);
    setCryptoError(null);
    const res = await jarvisApi.crypto(trimmed);
    if (res.ok && res.data) {
      setCryptoData(res.data);
    } else {
      setCryptoData(null);
      setCryptoError(res.error || "Failed to fetch crypto quote");
    }
    setCryptoLoading(false);
  }, []);

  const fetchStock = useCallback(async (symbol: string) => {
    const trimmed = symbol.trim().toUpperCase();
    if (!trimmed) {
      setStockError("Enter a stock ticker");
      return;
    }
    setStockLoading(true);
    setStockError(null);
    const res = await jarvisApi.stock(trimmed);
    if (res.ok && res.data) {
      setStockData(res.data);
    } else {
      setStockData(null);
      setStockError(res.error || "Failed to fetch stock quote");
    }
    setStockLoading(false);
  }, []);

  const fetchForex = useCallback(async (base: string, symbols: string) => {
    const trimmedBase = base.trim().toUpperCase();
    const trimmedSymbols = symbols.trim().toUpperCase();
    if (!trimmedBase || !trimmedSymbols) {
      setForexError("Enter base currency and target symbols");
      return;
    }
    setForexLoading(true);
    setForexError(null);
    const res = await jarvisApi.forex(trimmedBase, trimmedSymbols);
    if (res.ok && res.data) {
      setForexData(res.data);
    } else {
      setForexData(null);
      setForexError(res.error || "Failed to fetch forex rates");
    }
    setForexLoading(false);
  }, []);

  const handleSendNtfy = async (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const topic = ntfyTopic.trim();
    const message = ntfyMessage.trim();
    if (!topic) {
      setNtfyError("Topic is required");
      return;
    }
    if (!message) {
      setNtfyError("Message is required");
      return;
    }

    setNtfyLoading(true);
    setNtfyError(null);
    setNtfyData(null);

    const res = await jarvisApi.sendNtfy({
      topic,
      message,
      title: ntfyTitle.trim() || undefined,
      priority: ntfyPriority,
    });

    if (res.ok && res.data) {
      setNtfyData(res.data);
    } else {
      setNtfyError(res.error || "Failed to send notification");
    }
    setNtfyLoading(false);
  };

  useEffect(() => {
    void fetchStatus();
  }, [fetchStatus]);

  useEffect(() => {
    void fetchNews(newsSource);
  }, [fetchNews, newsSource]);

  const searchResults = extractSearchResults(searchData);

  return (
    <div className="space-y-4">
      {/* Connector Status */}
      <section className={CARD_CLASS}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Plug className="h-4 w-4 text-zinc-300" />
            <h2 className="text-sm font-medium text-white">Connector Status</h2>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${
                connected
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-white/[0.1] bg-white/[0.04] text-zinc-400"
              }`}
            >
              <Activity className="h-2.5 w-2.5" />
              {connected ? "Socket Online" : "Socket Idle"}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void fetchStatus()}
            disabled={statusLoading}
            className={`${SECONDARY_BTN_CLASS} inline-flex items-center gap-1.5 disabled:opacity-35`}
          >
            <RefreshCw
              className={`h-3 w-3 ${statusLoading ? "animate-spin" : ""}`}
            />
            Refresh
          </button>
        </div>

        <div className="mt-3">
          {statusError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {statusError}
            </p>
          )}
          {!statusError && statusLoading && !statusData && (
            <div className="flex items-center gap-2 py-2 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Loading connector health...
            </div>
          )}
          {!statusError && !statusLoading && !statusData && (
            <p className="text-xs text-zinc-500">
              No connector status payload available yet.
            </p>
          )}
          {statusData && (
            <pre className={PRE_CLASS}>{formatJson(statusData)}</pre>
          )}
        </div>
      </section>

      {/* Weather + Connector Web Search */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Weather Lookup */}
        <section className={CARD_CLASS}>
          <div className="flex items-center gap-2">
            <Cloud className="h-4 w-4 text-zinc-300" />
            <h3 className="text-sm font-medium text-white">Weather Lookup</h3>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void fetchWeather(city);
            }}
            className="mt-3 flex gap-2"
          >
            <input
              type="text"
              value={city}
              onChange={(e) => setCity(e.target.value)}
              placeholder="City (e.g. Pilani)"
              aria-label="Weather city"
              className={`${INPUT_CLASS} flex-1`}
            />
            <button
              type="submit"
              disabled={weatherLoading}
              className={`${PRIMARY_BTN_CLASS} inline-flex shrink-0 items-center gap-1.5`}
            >
              {weatherLoading && <Loader2 className="h-3 w-3 animate-spin" />}
              Lookup
            </button>
          </form>

          <div className="mt-3">
            {weatherError && (
              <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {weatherError}
              </p>
            )}
            {!weatherError && !weatherData && !weatherLoading && (
              <p className="text-xs text-zinc-500">
                Query live conditions for any city.
              </p>
            )}
            {weatherData && (
              <pre className={PRE_CLASS}>{formatJson(weatherData)}</pre>
            )}
          </div>
        </section>

        {/* Connector Web Search */}
        <section className={CARD_CLASS}>
          <div className="flex items-center gap-2">
            <Globe className="h-4 w-4 text-zinc-300" />
            <h3 className="text-sm font-medium text-white">
              Connector Web Search
            </h3>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void fetchSearch(searchQuery);
            }}
            className="mt-3 flex gap-2"
          >
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search the web via connector..."
              aria-label="Connector search query"
              className={`${INPUT_CLASS} flex-1`}
            />
            <button
              type="submit"
              disabled={searchLoading}
              className={`${PRIMARY_BTN_CLASS} inline-flex shrink-0 items-center gap-1.5`}
            >
              {searchLoading ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Search className="h-3 w-3" />
              )}
              Search
            </button>
          </form>

          <div className="mt-3">
            {searchError && (
              <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {searchError}
              </p>
            )}
            {!searchError && !searchData && !searchLoading && (
              <p className="text-xs text-zinc-500">
                Enter a query to fetch connector search results.
              </p>
            )}
            {searchData && searchResults.length > 0 ? (
              <ul className="jarvis-scroll max-h-48 space-y-2 overflow-auto pr-1">
                {searchResults.map((item, idx) => {
                  const title =
                    getStringField(item, ["title", "name"]) ||
                    `Result ${idx + 1}`;
                  const url = getStringField(item, ["url", "href", "link"]);
                  const snippet = getStringField(item, [
                    "snippet",
                    "body",
                    "summary",
                    "description",
                  ]);
                  return (
                    <li
                      key={`${title}-${idx}`}
                      className="rounded-xl border border-white/[0.06] bg-black/40 p-2.5"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <p className="text-xs font-medium text-zinc-100">
                          {title}
                        </p>
                        {url && (
                          <a
                            href={url}
                            target="_blank"
                            rel="noreferrer"
                            className="shrink-0 text-zinc-400 hover:text-white"
                            aria-label={`Open ${title}`}
                          >
                            <ExternalLink className="h-3 w-3" />
                          </a>
                        )}
                      </div>
                      {snippet && (
                        <p className="mt-1 line-clamp-2 text-[11px] text-zinc-400">
                          {snippet}
                        </p>
                      )}
                    </li>
                  );
                })}
              </ul>
            ) : (
              searchData && (
                <pre className={PRE_CLASS}>{formatJson(searchData)}</pre>
              )
            )}
          </div>
        </section>
      </div>

      {/* Live News Feeds */}
      <section className={CARD_CLASS}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Newspaper className="h-4 w-4 text-zinc-300" />
            <h3 className="text-sm font-medium text-white">Live News Feeds</h3>
          </div>
          <div className="flex flex-wrap items-center gap-1.5">
            {NEWS_TABS.map((tab) => {
              const active = newsSource === tab.id;
              return (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setNewsSource(tab.id)}
                  className={
                    active
                      ? "rounded-xl bg-white px-3 py-1.5 text-xs font-medium text-black"
                      : SECONDARY_BTN_CLASS
                  }
                >
                  {tab.label}
                </button>
              );
            })}
            <button
              type="button"
              onClick={() => void fetchNews(newsSource)}
              disabled={newsLoading}
              aria-label="Refresh news feed"
              className={`${SECONDARY_BTN_CLASS} inline-flex items-center gap-1 disabled:opacity-35`}
            >
              <RefreshCw
                className={`h-3 w-3 ${newsLoading ? "animate-spin" : ""}`}
              />
            </button>
          </div>
        </div>

        <div className="mt-3">
          {newsError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {newsError}
            </p>
          )}
          {!newsError && newsLoading && newsItems.length === 0 && (
            <div className="flex items-center gap-2 py-3 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Fetching {newsSource} stories...
            </div>
          )}
          {!newsError && !newsLoading && newsItems.length === 0 && (
            <p className="py-2 text-xs text-zinc-500">
              No stories returned for this feed.
            </p>
          )}
          {newsItems.length > 0 && (
            <ul className="jarvis-scroll max-h-64 space-y-2 overflow-auto pr-1">
              {newsItems.map((item, idx) => {
                const title =
                  getStringField(item, ["title", "headline", "name"]) ||
                  `Item ${idx + 1}`;
                const url = getStringField(item, ["url", "link", "href"]);
                const meta =
                  getStringField(item, [
                    "source",
                    "news_site",
                    "author",
                    "published_at",
                  ]) || null;
                return (
                  <li
                    key={`${newsSource}-${idx}-${title}`}
                    className="flex items-start justify-between gap-3 rounded-xl border border-white/[0.06] bg-black/40 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <p className="truncate text-xs text-zinc-100">{title}</p>
                      {meta && (
                        <p className="mt-0.5 font-mono text-[10px] text-zinc-500">
                          {meta}
                        </p>
                      )}
                    </div>
                    {url && (
                      <a
                        href={url}
                        target="_blank"
                        rel="noreferrer"
                        className="shrink-0 rounded-lg border border-white/[0.08] bg-white/[0.04] p-1 text-zinc-400 hover:bg-white/10 hover:text-white"
                        aria-label={`Open ${title}`}
                      >
                        <ExternalLink className="h-3 w-3" />
                      </a>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </div>
      </section>

      {/* Markets Row */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
        {/* Crypto */}
        <section className={CARD_CLASS}>
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-zinc-300" />
            <h3 className="text-sm font-medium text-white">Crypto</h3>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void fetchCrypto(cryptoSymbol);
            }}
            className="mt-3 flex gap-2"
          >
            <input
              type="text"
              value={cryptoSymbol}
              onChange={(e) => setCryptoSymbol(e.target.value)}
              placeholder="BTCUSDT"
              aria-label="Crypto symbol"
              className={`${INPUT_CLASS} min-w-0 flex-1 font-mono uppercase`}
            />
            <button
              type="submit"
              disabled={cryptoLoading}
              className={`${PRIMARY_BTN_CLASS} inline-flex shrink-0 items-center gap-1`}
            >
              {cryptoLoading && <Loader2 className="h-3 w-3 animate-spin" />}
              Get
            </button>
          </form>
          <div className="mt-3">
            {cryptoError && (
              <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {cryptoError}
              </p>
            )}
            {!cryptoError && !cryptoData && !cryptoLoading && (
              <p className="text-xs text-zinc-500">Fetch spot price data.</p>
            )}
            {cryptoData && (
              <pre className={PRE_CLASS}>{formatJson(cryptoData)}</pre>
            )}
          </div>
        </section>

        {/* Stock */}
        <section className={CARD_CLASS}>
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-zinc-300" />
            <h3 className="text-sm font-medium text-white">Stock</h3>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void fetchStock(stockSymbol);
            }}
            className="mt-3 flex gap-2"
          >
            <input
              type="text"
              value={stockSymbol}
              onChange={(e) => setStockSymbol(e.target.value)}
              placeholder="AAPL"
              aria-label="Stock symbol"
              className={`${INPUT_CLASS} min-w-0 flex-1 font-mono uppercase`}
            />
            <button
              type="submit"
              disabled={stockLoading}
              className={`${PRIMARY_BTN_CLASS} inline-flex shrink-0 items-center gap-1`}
            >
              {stockLoading && <Loader2 className="h-3 w-3 animate-spin" />}
              Get
            </button>
          </form>
          <div className="mt-3">
            {stockError && (
              <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {stockError}
              </p>
            )}
            {!stockError && !stockData && !stockLoading && (
              <p className="text-xs text-zinc-500">Fetch equity quote.</p>
            )}
            {stockData && (
              <pre className={PRE_CLASS}>{formatJson(stockData)}</pre>
            )}
          </div>
        </section>

        {/* Forex */}
        <section className={CARD_CLASS}>
          <div className="flex items-center gap-2">
            <TrendingUp className="h-4 w-4 text-zinc-300" />
            <h3 className="text-sm font-medium text-white">Forex</h3>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              void fetchForex(forexBase, forexSymbols);
            }}
            className="mt-3 space-y-2"
          >
            <div className="flex gap-2">
              <input
                type="text"
                value={forexBase}
                onChange={(e) => setForexBase(e.target.value)}
                placeholder="USD"
                aria-label="Forex base currency"
                className={`${INPUT_CLASS} w-20 font-mono uppercase`}
              />
              <input
                type="text"
                value={forexSymbols}
                onChange={(e) => setForexSymbols(e.target.value)}
                placeholder="EUR,INR"
                aria-label="Forex target symbols"
                className={`${INPUT_CLASS} min-w-0 flex-1 font-mono uppercase`}
              />
            </div>
            <button
              type="submit"
              disabled={forexLoading}
              className={`${PRIMARY_BTN_CLASS} inline-flex w-full items-center justify-center gap-1`}
            >
              {forexLoading && <Loader2 className="h-3 w-3 animate-spin" />}
              Get Rates
            </button>
          </form>
          <div className="mt-3">
            {forexError && (
              <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
                {forexError}
              </p>
            )}
            {!forexError && !forexData && !forexLoading && (
              <p className="text-xs text-zinc-500">Fetch FX conversion rates.</p>
            )}
            {forexData && (
              <pre className={PRE_CLASS}>{formatJson(forexData)}</pre>
            )}
          </div>
        </section>
      </div>

      {/* Phone Push (ntfy.sh) */}
      <section className={CARD_CLASS}>
        <div className="flex items-center gap-2">
          <Bell className="h-4 w-4 text-zinc-300" />
          <h3 className="text-sm font-medium text-white">
            Phone Push (ntfy.sh)
          </h3>
        </div>
        <form onSubmit={handleSendNtfy} className="mt-3 space-y-2.5">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <input
              type="text"
              value={ntfyTopic}
              onChange={(e) => setNtfyTopic(e.target.value)}
              placeholder="Topic (e.g. jarvis-alerts)"
              aria-label="ntfy topic"
              className={INPUT_CLASS}
            />
            <input
              type="text"
              value={ntfyTitle}
              onChange={(e) => setNtfyTitle(e.target.value)}
              placeholder="Title (optional)"
              aria-label="ntfy title"
              className={INPUT_CLASS}
            />
            <select
              value={ntfyPriority}
              onChange={(e) => setNtfyPriority(Number(e.target.value))}
              aria-label="ntfy priority"
              className={INPUT_CLASS}
            >
              <option value={1}>Priority 1 (Min)</option>
              <option value={2}>Priority 2 (Low)</option>
              <option value={3}>Priority 3 (Default)</option>
              <option value={4}>Priority 4 (High)</option>
              <option value={5}>Priority 5 (Urgent)</option>
            </select>
          </div>
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              value={ntfyMessage}
              onChange={(e) => setNtfyMessage(e.target.value)}
              placeholder="Push notification message..."
              aria-label="ntfy message"
              className={`${INPUT_CLASS} flex-1`}
            />
            <button
              type="submit"
              disabled={ntfyLoading}
              className={`${PRIMARY_BTN_CLASS} inline-flex shrink-0 items-center justify-center gap-1.5`}
            >
              {ntfyLoading ? (
                <Loader2 className="h-3 w-3 animate-spin" />
              ) : (
                <Send className="h-3 w-3" />
              )}
              Send Push
            </button>
          </div>
        </form>

        <div className="mt-3">
          {ntfyError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {ntfyError}
            </p>
          )}
          {ntfyData && (
            <pre className={PRE_CLASS}>{formatJson(ntfyData)}</pre>
          )}
        </div>
      </section>
    </div>
  );
}
