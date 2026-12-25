"use client";

import { useCallback, useEffect, useState, type FormEvent } from "react";
import {
  Activity,
  Brain,
  Database,
  Loader2,
  Plus,
  RefreshCw,
  Search,
  TrendingUp,
} from "lucide-react";
import {
  jarvisApi,
  type MemoryItem,
  type MetricItem,
} from "@/lib/jarvis/backend-client";

export interface AnalyticsPanelProps {
  connected?: boolean;
}

const INPUT_CLASS =
  "w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25";
const PRIMARY_BTN_CLASS =
  "inline-flex items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35";
const SECONDARY_BTN_CLASS =
  "inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-35";
const CARD_CLASS =
  "rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4";

function formatTimestamp(iso?: string): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return date.toLocaleString(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function AnalyticsPanel({ connected }: AnalyticsPanelProps) {
  // Log Metric form state
  const [category, setCategory] = useState("productivity");
  const [name, setName] = useState("");
  const [value, setValue] = useState("");
  const [unit, setUnit] = useState("");
  const [notes, setNotes] = useState("");
  const [loggingMetric, setLoggingMetric] = useState(false);
  const [logError, setLogError] = useState<string | null>(null);
  const [logSuccess, setLogSuccess] = useState<string | null>(null);

  // Metrics list & filter state
  const [metrics, setMetrics] = useState<MetricItem[]>([]);
  const [filterCategory, setFilterCategory] = useState("");
  const [loadingMetrics, setLoadingMetrics] = useState(false);
  const [metricsError, setMetricsError] = useState<string | null>(null);

  // Trends analyzer state
  const [trendName, setTrendName] = useState("");
  const [trendsData, setTrendsData] = useState<Record<string, unknown> | null>(
    null
  );
  const [loadingTrends, setLoadingTrends] = useState(false);
  const [trendsError, setTrendsError] = useState<string | null>(null);

  // Episodic Memory state
  const [memories, setMemories] = useState<MemoryItem[]>([]);
  const [memoryBackend, setMemoryBackend] = useState<string>("");
  const [memoryQuery, setMemoryQuery] = useState("");
  const [loadingMemory, setLoadingMemory] = useState(false);
  const [memoryError, setMemoryError] = useState<string | null>(null);

  // Add Memory state
  const [newMemoryText, setNewMemoryText] = useState("");
  const [newMemoryUserId, setNewMemoryUserId] = useState("");
  const [addingMemory, setAddingMemory] = useState(false);
  const [addMemoryError, setAddMemoryError] = useState<string | null>(null);
  const [addMemorySuccess, setAddMemorySuccess] = useState<string | null>(null);

  const fetchMetrics = useCallback(async (cat?: string) => {
    setLoadingMetrics(true);
    setMetricsError(null);
    const trimmed = (cat ?? "").trim();
    const res = await jarvisApi.listMetrics(trimmed || undefined);
    setLoadingMetrics(false);
    if (!res.ok || !res.data) {
      setMetricsError(res.error || "Failed to load metrics.");
      return;
    }
    setMetrics(Array.isArray(res.data.items) ? res.data.items : []);
  }, []);

  const fetchMemory = useCallback(async (q?: string) => {
    setLoadingMemory(true);
    setMemoryError(null);
    const trimmed = (q ?? "").trim();
    const res = await jarvisApi.getMemory(trimmed || undefined, 25);
    setLoadingMemory(false);
    if (!res.ok || !res.data) {
      setMemoryError(res.error || "Failed to load episodic memory.");
      return;
    }
    setMemories(Array.isArray(res.data.items) ? res.data.items : []);
    if (res.data.backend) {
      setMemoryBackend(res.data.backend);
    }
  }, []);

  useEffect(() => {
    void fetchMetrics();
    void fetchMemory();
  }, [fetchMetrics, fetchMemory]);

  const handleLogMetric = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setLogError(null);
    setLogSuccess(null);

    const cat = category.trim();
    const metricName = name.trim();
    const numericValue = Number(value);

    if (!cat) {
      setLogError("Category is required.");
      return;
    }
    if (!metricName) {
      setLogError("Metric name is required.");
      return;
    }
    if (value.trim() === "" || !Number.isFinite(numericValue)) {
      setLogError("Value must be a valid number.");
      return;
    }

    setLoggingMetric(true);
    const res = await jarvisApi.logMetric({
      category: cat,
      name: metricName,
      value: numericValue,
      unit: unit.trim() || undefined,
      notes: notes.trim() || undefined,
    });
    setLoggingMetric(false);

    if (!res.ok) {
      setLogError(res.error || "Could not log metric.");
      return;
    }

    setLogSuccess(`Logged ${metricName}: ${numericValue}${unit.trim() ? ` ${unit.trim()}` : ""}`);
    setName("");
    setValue("");
    setNotes("");
    await fetchMetrics(filterCategory);
  };

  const handleAnalyzeTrends = async () => {
    setLoadingTrends(true);
    setTrendsError(null);
    const res = await jarvisApi.metricsTrends(
      filterCategory.trim() || undefined,
      trendName.trim() || undefined
    );
    setLoadingTrends(false);
    if (!res.ok || !res.data) {
      setTrendsError(res.error || "Failed to analyze metric trends.");
      return;
    }
    setTrendsData(res.data);
  };

  const handleAddMemory = async (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    setAddMemoryError(null);
    setAddMemorySuccess(null);

    const text = newMemoryText.trim();
    if (!text) {
      setAddMemoryError("Memory text is required.");
      return;
    }

    setAddingMemory(true);
    const res = await jarvisApi.addMemory({
      text,
      user_id: newMemoryUserId.trim() || undefined,
    });
    setAddingMemory(false);

    if (!res.ok) {
      setAddMemoryError(res.error || "Failed to store memory.");
      return;
    }

    setAddMemorySuccess("Memory saved.");
    setNewMemoryText("");
    await fetchMemory(memoryQuery);
  };

  const handleFilterSubmit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void fetchMetrics(filterCategory);
  };

  const handleMemorySearch = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void fetchMemory(memoryQuery);
  };

  const normalizedBackend = memoryBackend.toLowerCase();
  const backendBadgeLabel =
    normalizedBackend === "mem0"
      ? "mem0"
      : normalizedBackend === "sqlite"
        ? "sqlite"
        : memoryBackend || "unknown";

  return (
    <div className="space-y-4">
      {/* Header status strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-1">
        <div className="flex items-center gap-2">
          <Activity className="h-4 w-4 text-zinc-300" />
          <h2 className="text-sm font-medium tracking-wide text-white">
            Analytics &amp; Episodic Memory
          </h2>
          {typeof connected === "boolean" && (
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider ${
                connected
                  ? "border-white/20 bg-white/10 text-white"
                  : "border-white/[0.08] bg-white/[0.03] text-zinc-500"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  connected ? "bg-white" : "bg-zinc-600"
                }`}
              />
              {connected ? "live" : "offline"}
            </span>
          )}
        </div>
        <button
          type="button"
          className={SECONDARY_BTN_CLASS}
          onClick={() => {
            void fetchMetrics(filterCategory);
            void fetchMemory(memoryQuery);
          }}
          disabled={loadingMetrics || loadingMemory}
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${
              loadingMetrics || loadingMemory ? "animate-spin" : ""
            }`}
          />
          Refresh All
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Left Column: Metrics Logging + List & Trends */}
        <div className="space-y-4">
          {/* Log Metric / Score Form */}
          <section className={CARD_CLASS}>
            <div className="mb-3 flex items-center gap-2">
              <Plus className="h-4 w-4 text-zinc-300" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                Log Metric / Score
              </h3>
            </div>

            <form onSubmit={handleLogMetric} className="space-y-3">
              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <div className="space-y-1">
                  <label
                    htmlFor="metric-category"
                    className="block text-[11px] text-zinc-400"
                  >
                    Category
                  </label>
                  <input
                    id="metric-category"
                    type="text"
                    value={category}
                    onChange={(e) => setCategory(e.target.value)}
                    placeholder="productivity, health, focus..."
                    className={INPUT_CLASS}
                  />
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="metric-name"
                    className="block text-[11px] text-zinc-400"
                  >
                    Metric Name
                  </label>
                  <input
                    id="metric-name"
                    type="text"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="deep_work_hours"
                    className={INPUT_CLASS}
                  />
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
                <div className="space-y-1">
                  <label
                    htmlFor="metric-value"
                    className="block text-[11px] text-zinc-400"
                  >
                    Value
                  </label>
                  <input
                    id="metric-value"
                    type="number"
                    step="any"
                    value={value}
                    onChange={(e) => setValue(e.target.value)}
                    placeholder="4.5"
                    className={INPUT_CLASS}
                  />
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="metric-unit"
                    className="block text-[11px] text-zinc-400"
                  >
                    Unit (optional)
                  </label>
                  <input
                    id="metric-unit"
                    type="text"
                    value={unit}
                    onChange={(e) => setUnit(e.target.value)}
                    placeholder="hrs, pts, %, ms"
                    className={INPUT_CLASS}
                  />
                </div>
              </div>

              <div className="space-y-1">
                <label
                  htmlFor="metric-notes"
                  className="block text-[11px] text-zinc-400"
                >
                  Notes (optional)
                </label>
                <input
                  id="metric-notes"
                  type="text"
                  value={notes}
                  onChange={(e) => setNotes(e.target.value)}
                  placeholder="Context, milestone, or observations"
                  className={INPUT_CLASS}
                />
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <button
                  type="submit"
                  disabled={loggingMetric}
                  className={PRIMARY_BTN_CLASS}
                >
                  {loggingMetric ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Plus className="h-3.5 w-3.5" />
                  )}
                  Log Metric
                </button>

                {logSuccess && (
                  <span className="text-[11px] text-zinc-300">
                    {logSuccess}
                  </span>
                )}
              </div>

              {logError && (
                <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-[11px] text-red-300">
                  {logError}
                </p>
              )}
            </form>
          </section>

          {/* Metrics List + Category Filter + Trends */}
          <section className={CARD_CLASS}>
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <TrendingUp className="h-4 w-4 text-zinc-300" />
                <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                  Metrics &amp; Trends
                </h3>
                <span className="rounded-full border border-white/[0.08] bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] text-zinc-400">
                  {metrics.length}
                </span>
              </div>

              <button
                type="button"
                onClick={() => void handleAnalyzeTrends()}
                disabled={loadingTrends}
                className={SECONDARY_BTN_CLASS}
              >
                {loadingTrends ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <TrendingUp className="h-3.5 w-3.5" />
                )}
                Analyze Trends
              </button>
            </div>

            {/* Filters */}
            <form
              onSubmit={handleFilterSubmit}
              className="mb-3 grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1fr_auto]"
            >
              <input
                type="text"
                value={filterCategory}
                onChange={(e) => setFilterCategory(e.target.value)}
                placeholder="Filter category..."
                aria-label="Filter metrics by category"
                className={INPUT_CLASS}
              />
              <input
                type="text"
                value={trendName}
                onChange={(e) => setTrendName(e.target.value)}
                placeholder="Trend metric name (opt)"
                aria-label="Optional metric name for trend analysis"
                className={INPUT_CLASS}
              />
              <button
                type="submit"
                disabled={loadingMetrics}
                className={SECONDARY_BTN_CLASS}
              >
                {loadingMetrics ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                Filter
              </button>
            </form>

            {trendsError && (
              <p className="mb-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-[11px] text-red-300">
                {trendsError}
              </p>
            )}

            {trendsData && (
              <div className="mb-3 space-y-1.5">
                <div className="flex items-center justify-between">
                  <span className="text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                    Trend Readout
                  </span>
                  <button
                    type="button"
                    onClick={() => setTrendsData(null)}
                    className="text-[10px] text-zinc-500 hover:text-zinc-300"
                  >
                    Clear
                  </button>
                </div>
                <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                  {JSON.stringify(trendsData, null, 2)}
                </pre>
              </div>
            )}

            {metricsError && (
              <p className="mb-3 rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-[11px] text-red-300">
                {metricsError}
              </p>
            )}

            {loadingMetrics && metrics.length === 0 ? (
              <div className="flex items-center justify-center gap-2 py-8 text-xs text-zinc-500">
                <Loader2 className="h-4 w-4 animate-spin" />
                Loading metrics...
              </div>
            ) : metrics.length === 0 ? (
              <div className="rounded-xl border border-dashed border-white/[0.08] py-8 text-center text-xs text-zinc-500">
                No metrics found
                {filterCategory.trim()
                  ? ` for category "${filterCategory.trim()}".`
                  : ". Log a metric above to begin tracking."}
              </div>
            ) : (
              <ul className="jarvis-scroll max-h-64 space-y-2 overflow-auto pr-1">
                {metrics.map((item, idx) => (
                  <li
                    key={item.id ?? `${item.category}-${item.name}-${idx}`}
                    className="rounded-xl border border-white/[0.06] bg-black/30 p-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-xs font-medium text-white">
                            {item.name}
                          </span>
                          <span className="rounded-md border border-white/[0.08] bg-white/[0.04] px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                            {item.category}
                          </span>
                        </div>
                        {item.notes && (
                          <p className="mt-1 text-[11px] text-zinc-400">
                            {item.notes}
                          </p>
                        )}
                      </div>
                      <div className="shrink-0 text-right">
                        <div className="font-mono text-xs font-semibold text-white">
                          {item.value}
                          {item.unit ? (
                            <span className="ml-1 font-normal text-zinc-400">
                              {item.unit}
                            </span>
                          ) : null}
                        </div>
                        {item.created_at && (
                          <div className="mt-0.5 text-[10px] text-zinc-500">
                            {formatTimestamp(item.created_at)}
                          </div>
                        )}
                      </div>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        {/* Right Column: Episodic Memory */}
        <section className={`${CARD_CLASS} flex flex-col gap-4`}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Brain className="h-4 w-4 text-zinc-300" />
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                Episodic Memory
              </h3>
            </div>
            <span
              className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.12] bg-white/[0.06] px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-zinc-200"
              title="Active memory backend"
            >
              <Database className="h-3 w-3 text-zinc-400" />
              {backendBadgeLabel}
            </span>
          </div>

          {/* Add Memory Form */}
          <form onSubmit={handleAddMemory} className="space-y-2.5">
            <div className="space-y-1">
              <label
                htmlFor="memory-text"
                className="block text-[11px] text-zinc-400"
              >
                Add Memory
              </label>
              <textarea
                id="memory-text"
                rows={3}
                value={newMemoryText}
                onChange={(e) => setNewMemoryText(e.target.value)}
                placeholder="Store a fact, preference, decision, or episode..."
                className={`${INPUT_CLASS} resize-none`}
              />
            </div>

            <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_auto]">
              <input
                type="text"
                value={newMemoryUserId}
                onChange={(e) => setNewMemoryUserId(e.target.value)}
                placeholder="User ID (optional)"
                aria-label="Optional user ID"
                className={INPUT_CLASS}
              />
              <button
                type="submit"
                disabled={addingMemory}
                className={PRIMARY_BTN_CLASS}
              >
                {addingMemory ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Plus className="h-3.5 w-3.5" />
                )}
                Save Memory
              </button>
            </div>

            {addMemorySuccess && (
              <p className="text-[11px] text-zinc-300">{addMemorySuccess}</p>
            )}
            {addMemoryError && (
              <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-[11px] text-red-300">
                {addMemoryError}
              </p>
            )}
          </form>

          <div className="h-px bg-white/[0.06]" />

          {/* Search Memory */}
          <form
            onSubmit={handleMemorySearch}
            className="flex flex-wrap items-center gap-2 sm:flex-nowrap"
          >
            <input
              type="text"
              value={memoryQuery}
              onChange={(e) => setMemoryQuery(e.target.value)}
              placeholder="Search episodic memory..."
              aria-label="Search episodic memory"
              className={INPUT_CLASS}
            />
            <button
              type="submit"
              disabled={loadingMemory}
              className={SECONDARY_BTN_CLASS}
            >
              {loadingMemory ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Search className="h-3.5 w-3.5" />
              )}
              Search
            </button>
            {memoryQuery && (
              <button
                type="button"
                className={SECONDARY_BTN_CLASS}
                onClick={() => {
                  setMemoryQuery("");
                  void fetchMemory("");
                }}
              >
                Clear
              </button>
            )}
          </form>

          {memoryError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-[11px] text-red-300">
              {memoryError}
            </p>
          )}

          {/* Memory Items List */}
          {loadingMemory && memories.length === 0 ? (
            <div className="flex items-center justify-center gap-2 py-8 text-xs text-zinc-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              Loading memory store...
            </div>
          ) : memories.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/[0.08] py-8 text-center text-xs text-zinc-500">
              {memoryQuery.trim()
                ? `No memories matched "${memoryQuery.trim()}".`
                : "No episodic memories recorded yet."}
            </div>
          ) : (
            <ul className="jarvis-scroll max-h-96 space-y-2 overflow-auto pr-1">
              {memories.map((item, idx) => (
                <li
                  key={item.id ?? `mem-${idx}`}
                  className="rounded-xl border border-white/[0.06] bg-black/30 p-3"
                >
                  <p className="text-xs leading-relaxed text-zinc-200">
                    {item.text}
                  </p>
                  <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-[10px] text-zinc-500">
                    <div className="flex items-center gap-2 font-mono">
                      {item.id !== undefined && <span>#{String(item.id)}</span>}
                      {item.user_id && <span>user:{item.user_id}</span>}
                    </div>
                    {item.created_at && (
                      <span>{formatTimestamp(item.created_at)}</span>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
