"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Bot,
  Check,
  ExternalLink,
  Globe,
  Inbox,
  Loader2,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  Sparkles,
  Terminal,
  X,
} from "lucide-react";
import { jarvisApi, type OpenLoopItem } from "@/lib/jarvis/backend-client";

export interface BrowserPanelProps {
  connected?: boolean;
}

type Priority = "P1" | "P2" | "P3" | "P4" | "P5";
type LoopFilter = "open" | "done" | "dismissed" | "all";

const PRIORITIES: Priority[] = ["P1", "P2", "P3", "P4", "P5"];

const EXTENSION_PRESETS: Array<{
  label: string;
  action: string;
  params: string;
}> = [
  { label: "active_tab", action: "get_active_tab", params: "{}" },
  { label: "read_dom", action: "extract_text", params: '{"selector":"body"}' },
  { label: "click", action: "click", params: '{"selector":"button"}' },
];

function formatJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function BrowserPanel({ connected }: BrowserPanelProps) {
  // Chrome CDP Status & Controls
  const [cdpStatus, setCdpStatus] = useState<Record<string, unknown> | null>(
    null
  );
  const [tabs, setTabs] = useState<Array<Record<string, unknown>>>([]);
  const [cdpLoading, setCdpLoading] = useState(false);
  const [cdpError, setCdpError] = useState<string | null>(null);
  const [launchLoading, setLaunchLoading] = useState(false);
  const [openUrl, setOpenUrl] = useState("https://");
  const [openLoading, setOpenLoading] = useState(false);
  const [cdpActionResult, setCdpActionResult] = useState<unknown>(null);

  // Autonomous Chrome Takeover Task
  const [taskGoal, setTaskGoal] = useState("");
  const [taskStartUrl, setTaskStartUrl] = useState("");
  const [taskMaxSteps, setTaskMaxSteps] = useState(8);
  const [taskLoading, setTaskLoading] = useState(false);
  const [taskError, setTaskError] = useState<string | null>(null);
  const [taskResult, setTaskResult] = useState<unknown>(null);

  // Manifest V3 Extension Command Runner
  const [extAction, setExtAction] = useState("get_active_tab");
  const [extParams, setExtParams] = useState("{}");
  const [extLoading, setExtLoading] = useState(false);
  const [extError, setExtError] = useState<string | null>(null);
  const [extResult, setExtResult] = useState<unknown>(null);

  // Wakeup Briefing
  const [briefingLoading, setBriefingLoading] = useState(false);
  const [briefingError, setBriefingError] = useState<string | null>(null);
  const [briefingResult, setBriefingResult] = useState<unknown>(null);

  // Open Loops Triage Board
  const [loops, setLoops] = useState<OpenLoopItem[]>([]);
  const [loopFilter, setLoopFilter] = useState<LoopFilter>("open");
  const [loopsLoading, setLoopsLoading] = useState(false);
  const [loopsError, setLoopsError] = useState<string | null>(null);
  const [newLoopSource, setNewLoopSource] = useState("browser");
  const [newLoopTitle, setNewLoopTitle] = useState("");
  const [newLoopPriority, setNewLoopPriority] = useState<Priority>("P3");
  const [creatingLoop, setCreatingLoop] = useState(false);
  const [updatingLoopId, setUpdatingLoopId] = useState<number | null>(null);

  const loadBrowserState = useCallback(async () => {
    setCdpLoading(true);
    setCdpError(null);
    const [statusRes, tabsRes] = await Promise.all([
      jarvisApi.browserStatus(),
      jarvisApi.browserTabs(),
    ]);
    if (statusRes.ok && statusRes.data) {
      setCdpStatus(statusRes.data);
    } else if (!statusRes.ok) {
      setCdpError(statusRes.error || "Unable to fetch browser status");
    }
    if (tabsRes.ok && tabsRes.data) {
      setTabs(Array.isArray(tabsRes.data.tabs) ? tabsRes.data.tabs : []);
    } else if (!tabsRes.ok && statusRes.ok) {
      setCdpError(tabsRes.error || "Unable to fetch browser tabs");
    }
    setCdpLoading(false);
  }, []);

  const loadLoops = useCallback(async (filter: LoopFilter) => {
    setLoopsLoading(true);
    setLoopsError(null);
    const res = await jarvisApi.listOpenLoops(
      filter === "all" ? undefined : filter
    );
    if (res.ok && res.data) {
      setLoops(Array.isArray(res.data.items) ? res.data.items : []);
    } else {
      setLoopsError(res.error || "Unable to load open loops");
    }
    setLoopsLoading(false);
  }, []);

  useEffect(() => {
    void loadBrowserState();
  }, [loadBrowserState]);

  useEffect(() => {
    void loadLoops(loopFilter);
  }, [loadLoops, loopFilter]);

  const handleLaunchChrome = async () => {
    setLaunchLoading(true);
    setCdpError(null);
    const cleanUrl = openUrl.trim();
    const targetUrl =
      cleanUrl && cleanUrl !== "https://" ? cleanUrl : undefined;
    const res = await jarvisApi.browserLaunch(targetUrl);
    if (res.ok) {
      setCdpActionResult(res.data ?? { launched: true });
      void loadBrowserState();
    } else {
      setCdpError(res.error || "Failed to launch Chrome CDP");
    }
    setLaunchLoading(false);
  };

  const handleOpenUrl = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanUrl = openUrl.trim();
    if (!cleanUrl || cleanUrl === "https://") {
      setCdpError("Enter a valid URL to open.");
      return;
    }
    setOpenLoading(true);
    setCdpError(null);
    const res = await jarvisApi.browserOpen(cleanUrl);
    if (res.ok) {
      setCdpActionResult(res.data ?? { opened: cleanUrl });
      void loadBrowserState();
    } else {
      setCdpError(res.error || "Failed to open URL");
    }
    setOpenLoading(false);
  };

  const handleRunTask = async (e: React.FormEvent) => {
    e.preventDefault();
    const goal = taskGoal.trim();
    if (!goal) {
      setTaskError("Enter an autonomous task goal.");
      return;
    }
    setTaskLoading(true);
    setTaskError(null);
    setTaskResult(null);
    const safeSteps = Number.isFinite(taskMaxSteps)
      ? Math.max(1, Math.min(50, Math.round(taskMaxSteps)))
      : 8;
    const res = await jarvisApi.browserTask({
      goal,
      start_url: taskStartUrl.trim() || undefined,
      max_steps: safeSteps,
    });
    if (res.ok) {
      setTaskResult(res.data);
    } else {
      setTaskError(res.error || "Browser task failed");
    }
    setTaskLoading(false);
  };

  const handleRunExtensionCommand = async (e: React.FormEvent) => {
    e.preventDefault();
    const action = extAction.trim();
    if (!action) {
      setExtError("Enter an extension action name.");
      return;
    }
    let parsedParams: Record<string, unknown> = {};
    const rawParams = extParams.trim();
    if (rawParams) {
      try {
        const parsed: unknown = JSON.parse(rawParams);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
          setExtError("Params must be a valid JSON object.");
          return;
        }
        parsedParams = parsed as Record<string, unknown>;
      } catch {
        setExtError("Invalid JSON in params field.");
        return;
      }
    }
    setExtLoading(true);
    setExtError(null);
    setExtResult(null);
    const res = await jarvisApi.extensionCommand({
      action,
      params: parsedParams,
    });
    if (res.ok) {
      setExtResult(res.data);
    } else {
      setExtError(res.error || "Extension command failed");
    }
    setExtLoading(false);
  };

  const handleGenerateBriefing = async () => {
    setBriefingLoading(true);
    setBriefingError(null);
    const res = await jarvisApi.getBriefing();
    if (res.ok) {
      setBriefingResult(res.data);
    } else {
      setBriefingError(res.error || "Failed to generate wakeup briefing");
    }
    setBriefingLoading(false);
  };

  const handleCreateLoop = async (e: React.FormEvent) => {
    e.preventDefault();
    const title = newLoopTitle.trim();
    const source = newLoopSource.trim() || "manual";
    if (!title) {
      setLoopsError("Enter a title for the open loop.");
      return;
    }
    setCreatingLoop(true);
    setLoopsError(null);
    const res = await jarvisApi.createOpenLoop({
      source,
      title,
      priority: newLoopPriority,
    });
    if (res.ok) {
      setNewLoopTitle("");
      void loadLoops(loopFilter);
    } else {
      setLoopsError(res.error || "Failed to create open loop");
    }
    setCreatingLoop(false);
  };

  const handleUpdateLoopStatus = async (
    id: number,
    status: "done" | "dismissed"
  ) => {
    setUpdatingLoopId(id);
    setLoopsError(null);
    const res = await jarvisApi.updateOpenLoop(id, { status });
    if (res.ok) {
      void loadLoops(loopFilter);
    } else {
      setLoopsError(res.error || `Failed to mark loop as ${status}`);
    }
    setUpdatingLoopId(null);
  };

  const cdpOnline = Boolean(
    cdpStatus &&
      (cdpStatus.connected === true ||
        cdpStatus.running === true ||
        cdpStatus.ok === true ||
        cdpStatus.status === "connected" ||
        cdpStatus.status === "online")
  );

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Globe className="h-4 w-4 text-zinc-300" />
          <h2 className="text-sm font-medium tracking-tight text-white">
            Browser &amp; Triage
          </h2>
          {typeof connected === "boolean" && (
            <span
              className={`rounded-full border px-2 py-0.5 font-mono text-[10px] uppercase tracking-wider ${
                connected
                  ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                  : "border-white/[0.1] bg-white/[0.04] text-zinc-400"
              }`}
            >
              {connected ? "WS Live" : "WS Offline"}
            </span>
          )}
        </div>
        <button
          type="button"
          onClick={() => {
            void loadBrowserState();
            void loadLoops(loopFilter);
          }}
          disabled={cdpLoading || loopsLoading}
          className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
        >
          <RefreshCw
            className={`h-3.5 w-3.5 ${
              cdpLoading || loopsLoading ? "animate-spin" : ""
            }`}
          />
          Sync All
        </button>
      </div>

      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {/* Chrome CDP Status & Controls */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Globe className="h-4 w-4 text-zinc-400" />
              <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-200">
                Chrome CDP Bridge
              </h3>
            </div>
            <div className="flex items-center gap-2">
              <span
                className={`rounded-full border px-2 py-0.5 font-mono text-[10px] uppercase ${
                  cdpOnline
                    ? "border-emerald-500/30 bg-emerald-500/10 text-emerald-300"
                    : "border-white/[0.1] bg-black/40 text-zinc-400"
                }`}
              >
                {cdpLoading
                  ? "Checking"
                  : cdpOnline
                    ? "Connected"
                    : "Disconnected"}
              </span>
              <button
                type="button"
                onClick={() => void loadBrowserState()}
                disabled={cdpLoading}
                className="rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
              >
                Refresh
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => void handleLaunchChrome()}
              disabled={launchLoading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {launchLoading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Rocket className="h-3.5 w-3.5" />
              )}
              Launch Chrome
            </button>
            <form
              onSubmit={handleOpenUrl}
              className="flex min-w-[200px] flex-1 items-center gap-2"
            >
              <input
                type="text"
                value={openUrl}
                onChange={(e) => setOpenUrl(e.target.value)}
                placeholder="https://example.com"
                className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
              <button
                type="submit"
                disabled={openLoading}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-2 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
              >
                {openLoading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <ExternalLink className="h-3.5 w-3.5" />
                )}
                Open
              </button>
            </form>
          </div>

          {cdpError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {cdpError}
            </p>
          )}

          <div className="space-y-1.5">
            <div className="flex items-center justify-between text-[11px] text-zinc-400">
              <span>Open Tabs ({tabs.length})</span>
            </div>
            {tabs.length === 0 ? (
              <div className="rounded-xl border border-dashed border-white/[0.08] bg-black/25 px-3 py-4 text-center text-xs text-zinc-500">
                No active CDP tabs reported.
              </div>
            ) : (
              <ul className="jarvis-scroll max-h-40 space-y-1.5 overflow-auto pr-1">
                {tabs.map((tab, idx) => {
                  const title =
                    typeof tab.title === "string" && tab.title.trim()
                      ? tab.title
                      : "Untitled Tab";
                  const url = typeof tab.url === "string" ? tab.url : "";
                  const id =
                    typeof tab.id === "string" || typeof tab.id === "number"
                      ? String(tab.id)
                      : String(idx);
                  return (
                    <li
                      key={id}
                      className="flex items-center justify-between gap-2 rounded-xl border border-white/[0.06] bg-black/35 px-3 py-2"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-xs text-zinc-200">{title}</p>
                        {url && (
                          <p className="truncate font-mono text-[10px] text-zinc-500">
                            {url}
                          </p>
                        )}
                      </div>
                      {url && /^https?:\/\//i.test(url) && (
                        <a
                          href={url}
                          target="_blank"
                          rel="noreferrer"
                          className="shrink-0 rounded-lg border border-white/[0.08] p-1 text-zinc-400 hover:bg-white/10 hover:text-white"
                          title="Open in new tab"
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

          {cdpActionResult !== null && (
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {formatJson(cdpActionResult)}
            </pre>
          )}
        </section>

        {/* Wakeup Briefing Generator */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Sparkles className="h-4 w-4 text-zinc-400" />
              <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-200">
                Wakeup Briefing
              </h3>
            </div>
            <button
              type="button"
              onClick={() => void handleGenerateBriefing()}
              disabled={briefingLoading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {briefingLoading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Sparkles className="h-3.5 w-3.5" />
              )}
              Generate
            </button>
          </div>
          <p className="text-xs text-zinc-400">
            Compile open loops, priorities, and current context into a single
            wakeup digest.
          </p>

          {briefingError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {briefingError}
            </p>
          )}

          {briefingResult !== null ? (
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {formatJson(briefingResult)}
            </pre>
          ) : (
            <div className="rounded-xl border border-dashed border-white/[0.08] bg-black/25 px-3 py-6 text-center text-xs text-zinc-500">
              No briefing generated yet. Click Generate to pull latest state.
            </div>
          )}
        </section>

        {/* Autonomous Chrome Takeover Task */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex items-center gap-2">
            <Bot className="h-4 w-4 text-zinc-400" />
            <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-200">
              Autonomous Chrome Takeover
            </h3>
          </div>
          <form onSubmit={handleRunTask} className="space-y-2.5">
            <input
              type="text"
              value={taskGoal}
              onChange={(e) => setTaskGoal(e.target.value)}
              placeholder="Goal (e.g. Find the latest release notes and summarize)"
              className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
              <input
                type="text"
                value={taskStartUrl}
                onChange={(e) => setTaskStartUrl(e.target.value)}
                placeholder="Start URL (optional)"
                className="sm:col-span-2 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
              <input
                type="number"
                min={1}
                max={50}
                value={taskMaxSteps}
                onChange={(e) => setTaskMaxSteps(Number(e.target.value))}
                placeholder="Max steps"
                className="rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-zinc-500">
                Max steps: {Math.max(1, Math.min(50, taskMaxSteps || 8))}
              </span>
              <button
                type="submit"
                disabled={taskLoading}
                className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
              >
                {taskLoading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                Run Task
              </button>
            </div>
          </form>

          {taskError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {taskError}
            </p>
          )}

          {taskResult !== null && (
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {formatJson(taskResult)}
            </pre>
          )}
        </section>

        {/* Manifest V3 Extension Command Runner */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Terminal className="h-4 w-4 text-zinc-400" />
              <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-200">
                MV3 Extension Command
              </h3>
            </div>
            <div className="flex items-center gap-1">
              {EXTENSION_PRESETS.map((preset) => (
                <button
                  key={preset.action}
                  type="button"
                  onClick={() => {
                    setExtAction(preset.action);
                    setExtParams(preset.params);
                    setExtError(null);
                  }}
                  className="rounded-lg border border-white/[0.08] bg-white/[0.03] px-2 py-0.5 font-mono text-[10px] text-zinc-400 hover:bg-white/10 hover:text-white"
                >
                  {preset.label}
                </button>
              ))}
            </div>
          </div>

          <form onSubmit={handleRunExtensionCommand} className="space-y-2.5">
            <input
              type="text"
              value={extAction}
              onChange={(e) => setExtAction(e.target.value)}
              placeholder="action (e.g. get_active_tab)"
              className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 font-mono text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <textarea
              rows={3}
              value={extParams}
              onChange={(e) => setExtParams(e.target.value)}
              placeholder='{"selector": "body"}'
              className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 font-mono text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={extLoading}
                className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
              >
                {extLoading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Play className="h-3.5 w-3.5" />
                )}
                Execute
              </button>
            </div>
          </form>

          {extError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {extError}
            </p>
          )}

          {extResult !== null && (
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {formatJson(extResult)}
            </pre>
          )}
        </section>

        {/* Open Loops Triage Board */}
        <section className="xl:col-span-2 rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Inbox className="h-4 w-4 text-zinc-400" />
              <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-200">
                Open Loops Triage Board
              </h3>
              <span className="rounded-full border border-white/[0.08] bg-black/40 px-2 py-0.5 font-mono text-[10px] text-zinc-400">
                {loops.length}
              </span>
            </div>
            <div className="flex items-center gap-1">
              {(["open", "done", "dismissed", "all"] as LoopFilter[]).map(
                (filter) => (
                  <button
                    key={filter}
                    type="button"
                    onClick={() => setLoopFilter(filter)}
                    className={`rounded-xl border px-2.5 py-1 text-[11px] capitalize transition-colors ${
                      loopFilter === filter
                        ? "border-white/30 bg-white/15 text-white"
                        : "border-white/[0.08] bg-white/[0.03] text-zinc-400 hover:bg-white/[0.07] hover:text-zinc-200"
                    }`}
                  >
                    {filter}
                  </button>
                )
              )}
              <button
                type="button"
                onClick={() => void loadLoops(loopFilter)}
                disabled={loopsLoading}
                className="ml-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-2.5 py-1 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                title="Refresh open loops"
              >
                <RefreshCw
                  className={`h-3 w-3 ${loopsLoading ? "animate-spin" : ""}`}
                />
              </button>
            </div>
          </div>

          {/* Create Open Loop Form */}
          <form
            onSubmit={handleCreateLoop}
            className="grid grid-cols-1 gap-2 sm:grid-cols-12"
          >
            <input
              type="text"
              value={newLoopSource}
              onChange={(e) => setNewLoopSource(e.target.value)}
              placeholder="Source (e.g. email, browser)"
              className="sm:col-span-2 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <input
              type="text"
              value={newLoopTitle}
              onChange={(e) => setNewLoopTitle(e.target.value)}
              placeholder="Open loop title..."
              className="sm:col-span-6 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <select
              value={newLoopPriority}
              onChange={(e) => setNewLoopPriority(e.target.value as Priority)}
              className="sm:col-span-2 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white outline-none focus:border-white/25"
            >
              {PRIORITIES.map((p) => (
                <option key={p} value={p} className="bg-zinc-950 text-white">
                  {p}
                </option>
              ))}
            </select>
            <button
              type="submit"
              disabled={creatingLoop}
              className="sm:col-span-2 inline-flex items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {creatingLoop ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Add Loop
            </button>
          </form>

          {loopsError && (
            <p className="rounded-xl border border-red-500/20 bg-red-500/10 px-3 py-2 text-xs text-red-300">
              {loopsError}
            </p>
          )}

          {loopsLoading && loops.length === 0 ? (
            <div className="flex items-center justify-center gap-2 rounded-xl border border-white/[0.06] bg-black/25 py-6 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Loading open loops...
            </div>
          ) : loops.length === 0 ? (
            <div className="rounded-xl border border-dashed border-white/[0.08] bg-black/25 px-3 py-6 text-center text-xs text-zinc-500">
              No loops in &ldquo;{loopFilter}&rdquo; view.
            </div>
          ) : (
            <ul className="jarvis-scroll max-h-72 space-y-2 overflow-auto pr-1">
              {loops.map((loop) => {
                const isUpdating = updatingLoopId === loop.id;
                return (
                  <li
                    key={loop.id}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-white/[0.07] bg-black/35 px-3 py-2.5"
                  >
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded-md border border-white/[0.12] bg-white/[0.06] px-1.5 py-0.5 font-mono text-[10px] font-medium text-zinc-200">
                          {loop.priority}
                        </span>
                        <span className="rounded-md border border-white/[0.08] bg-black/40 px-1.5 py-0.5 font-mono text-[10px] uppercase text-zinc-400">
                          {loop.source}
                        </span>
                        <span className="text-[10px] uppercase text-zinc-500">
                          {loop.status}
                        </span>
                      </div>
                      <p className="truncate text-xs text-white">
                        {loop.title}
                      </p>
                      {loop.summary && (
                        <p className="truncate text-[11px] text-zinc-400">
                          {loop.summary}
                        </p>
                      )}
                    </div>

                    {loop.status === "open" && (
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() =>
                            void handleUpdateLoopStatus(loop.id, "done")
                          }
                          disabled={isUpdating}
                          className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                        >
                          {isUpdating ? (
                            <Loader2 className="h-3 w-3 animate-spin" />
                          ) : (
                            <Check className="h-3 w-3" />
                          )}
                          Done
                        </button>
                        <button
                          type="button"
                          onClick={() =>
                            void handleUpdateLoopStatus(loop.id, "dismissed")
                          }
                          disabled={isUpdating}
                          className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                        >
                          <X className="h-3 w-3" />
                          Dismiss
                        </button>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
      </div>
    </div>
  );
}
