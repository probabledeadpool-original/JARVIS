"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity,
  AppWindow,
  ChevronLeft,
  ChevronRight,
  Cpu,
  Eye,
  LayoutGrid,
  Loader2,
  Minimize2,
  Play,
  RefreshCw,
  Search,
  Terminal,
  AlertCircle,
  CheckCircle2,
} from "lucide-react";
import { jarvisApi } from "@/lib/jarvis/backend-client";

export interface OSControlPanelProps {
  connected?: boolean;
}

const SCREEN_OPERATOR_PRESETS = [
  "What's on my screen?",
  "Calculate 25 * 48 in Calculator",
] as const;

const EXAMPLE_COMMANDS = [
  "check battery and cpu",
  "list open windows",
  "mute volume",
] as const;

const WINDOW_ROW_ACTIONS = [
  { label: "Focus", action: "focus" },
  { label: "Min", action: "minimize" },
  { label: "Max", action: "maximize" },
  { label: "Snap L", action: "snap_left" },
  { label: "Snap R", action: "snap_right" },
  { label: "Close", action: "close" },
] as const;

function readString(
  obj: Record<string, unknown>,
  keys: string[]
): string | undefined {
  for (const key of keys) {
    const val = obj[key];
    if (typeof val === "string" && val.trim().length > 0) return val.trim();
    if (typeof val === "number" && Number.isFinite(val)) return String(val);
    if (typeof val === "boolean") return val ? "Yes" : "No";
  }
  return undefined;
}

function getAppName(app: Record<string, unknown>, index: number): string {
  return (
    readString(app, ["name", "title", "app_name", "display_name", "id"]) ??
    `App ${index + 1}`
  );
}

function getAppMeta(app: Record<string, unknown>): string | undefined {
  return readString(app, ["category", "publisher", "path", "exe", "version"]);
}

function getWindowTitle(win: Record<string, unknown>, index: number): string {
  return (
    readString(win, ["title", "name", "window_title", "caption"]) ??
    `Window ${index + 1}`
  );
}

function getWindowMeta(win: Record<string, unknown>): string | undefined {
  const parts: string[] = [];
  const process = readString(win, ["process", "app", "exe", "process_name"]);
  const pid = readString(win, ["pid"]);
  const hwnd = readString(win, ["hwnd", "id"]);
  if (process) parts.push(process);
  if (pid) parts.push(`PID ${pid}`);
  if (hwnd) parts.push(`#${hwnd}`);
  return parts.length > 0 ? parts.join(" · ") : undefined;
}

function getWindowHwnd(win: Record<string, unknown>): number | undefined {
  for (const key of ["hwnd", "id"]) {
    const val = win[key];
    if (typeof val === "number" && Number.isFinite(val)) return val;
    if (typeof val === "string" && val.trim().length > 0) {
      const parsed = Number(val.trim());
      if (Number.isFinite(parsed)) return parsed;
    }
  }
  return undefined;
}

function formatExecutedActions(result: Record<string, unknown>): string[] {
  const raw = result.actions ?? result.executed_actions ?? result.steps;
  if (!Array.isArray(raw)) return [];
  return raw
    .map((item) => {
      if (typeof item === "string") return item.trim();
      if (item && typeof item === "object") {
        const obj = item as Record<string, unknown>;
        const action = readString(obj, ["action", "type", "tool", "name"]);
        const detail = readString(obj, [
          "description",
          "detail",
          "target",
          "text",
          "key",
          "result",
          "status",
        ]);
        if (action && detail) return `${action}: ${detail}`;
        if (action) return action;
        if (detail) return detail;
        return JSON.stringify(obj);
      }
      return String(item);
    })
    .filter((entry) => entry.length > 0);
}

function formatTelemetryEntries(
  status: Record<string, unknown>
): Array<{ label: string; value: string }> {
  const entries: Array<{ label: string; value: string }> = [];
  for (const [key, val] of Object.entries(status)) {
    if (val === null || val === undefined) continue;
    if (typeof val === "string" || typeof val === "number" || typeof val === "boolean") {
      entries.push({
        label: key.replace(/_/g, " "),
        value: typeof val === "boolean" ? (val ? "Active" : "Inactive") : String(val),
      });
    } else if (typeof val === "object" && !Array.isArray(val)) {
      const nested = val as Record<string, unknown>;
      const pct = readString(nested, ["percent", "pct", "level", "usage"]);
      if (pct !== undefined) {
        entries.push({
          label: key.replace(/_/g, " "),
          value: pct.endsWith("%") ? pct : `${pct}%`,
        });
      }
    }
    if (entries.length >= 8) break;
  }
  return entries;
}

export function OSControlPanel({ connected }: OSControlPanelProps) {
  // Screen-Vision Operator state
  const [operateInstruction, setOperateInstruction] = useState("");
  const [operateLoading, setOperateLoading] = useState(false);
  const [operateError, setOperateError] = useState<string | null>(null);
  const [operateResult, setOperateResult] = useState<Record<string, unknown> | null>(null);
  const [lastInstruction, setLastInstruction] = useState<string | null>(null);

  // Command bar state
  const [command, setCommand] = useState("");
  const [cmdLoading, setCmdLoading] = useState(false);
  const [cmdError, setCmdError] = useState<string | null>(null);
  const [cmdResult, setCmdResult] = useState<Record<string, unknown> | null>(null);
  const [lastCommand, setLastCommand] = useState<string | null>(null);
  const [launchingApp, setLaunchingApp] = useState<string | null>(null);

  // System status state
  const [statusData, setStatusData] = useState<Record<string, unknown> | null>(null);
  const [statusLoading, setStatusLoading] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);

  // Installed apps state
  const [apps, setApps] = useState<Array<Record<string, unknown>>>([]);
  const [appsLoading, setAppsLoading] = useState(false);
  const [appsError, setAppsError] = useState<string | null>(null);
  const [appSearch, setAppSearch] = useState("");

  // Open windows state
  const [windowsList, setWindowsList] = useState<Array<Record<string, unknown>>>([]);
  const [windowsLoading, setWindowsLoading] = useState(false);
  const [windowsError, setWindowsError] = useState<string | null>(null);
  const [windowActionKey, setWindowActionKey] = useState<string | null>(null);

  const loadStatus = useCallback(async () => {
    setStatusLoading(true);
    setStatusError(null);
    const res = await jarvisApi.osStatus();
    if (res.ok && res.data) {
      setStatusData(res.data);
    } else {
      setStatusError(res.error ?? "Failed to load system status");
    }
    setStatusLoading(false);
  }, []);

  const loadApps = useCallback(async (refresh = false) => {
    setAppsLoading(true);
    setAppsError(null);
    const res = await jarvisApi.osApps(refresh);
    if (res.ok && res.data) {
      setApps(Array.isArray(res.data.apps) ? res.data.apps : []);
    } else {
      setAppsError(res.error ?? "Failed to load installed apps");
    }
    setAppsLoading(false);
  }, []);

  const loadWindows = useCallback(async () => {
    setWindowsLoading(true);
    setWindowsError(null);
    const res = await jarvisApi.osWindows();
    if (res.ok && res.data) {
      setWindowsList(Array.isArray(res.data.windows) ? res.data.windows : []);
    } else {
      setWindowsError(res.error ?? "Failed to load open windows");
    }
    setWindowsLoading(false);
  }, []);

  useEffect(() => {
    void loadStatus();
    void loadApps(false);
    void loadWindows();
  }, [loadStatus, loadApps, loadWindows]);

  const runOperateScreen = useCallback(
    async (instruction: string) => {
      const trimmed = instruction.trim();
      if (!trimmed) return;
      setOperateLoading(true);
      setOperateError(null);
      setLastInstruction(trimmed);
      const res = await jarvisApi.osOperateScreen(trimmed);
      if (res.ok && res.data) {
        setOperateResult(res.data);
        void loadWindows();
      } else {
        setOperateResult(null);
        setOperateError(res.error ?? "Screen operation failed");
      }
      setOperateLoading(false);
    },
    [loadWindows]
  );

  const handleOperateSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void runOperateScreen(operateInstruction);
  };

  const handleWindowAction = useCallback(
    async (action: string, target?: string, hwnd?: number, key?: string) => {
      const actionKey = key ?? `${hwnd ?? target ?? "desktop"}-${action}`;
      setWindowActionKey(actionKey);
      setWindowsError(null);
      const res = await jarvisApi.osWindowAction(action, target, hwnd);
      if (!res.ok) {
        setWindowsError(res.error ?? `Window action "${action}" failed`);
      }
      await loadWindows();
      setWindowActionKey(null);
    },
    [loadWindows]
  );

  const runCommand = useCallback(async (text: string) => {
    const trimmed = text.trim();
    if (!trimmed) return;
    setCmdLoading(true);
    setCmdError(null);
    setLastCommand(trimmed);
    const res = await jarvisApi.osCommand(trimmed);
    if (res.ok && res.data) {
      setCmdResult(res.data);
    } else {
      setCmdResult(null);
      setCmdError(res.error ?? "Command failed");
    }
    setCmdLoading(false);
  }, []);

  const handleSubmit = (e: React.FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    void runCommand(command);
  };

  const handleAppClick = async (name: string) => {
    setLaunchingApp(name);
    await runCommand(`open ${name}`);
    setLaunchingApp(null);
  };

  const filteredApps = useMemo(() => {
    const q = appSearch.trim().toLowerCase();
    if (!q) return apps;
    return apps.filter((app, idx) => {
      const name = getAppName(app, idx).toLowerCase();
      const meta = (getAppMeta(app) ?? "").toLowerCase();
      return name.includes(q) || meta.includes(q);
    });
  }, [apps, appSearch]);

  const telemetryEntries = useMemo(
    () => (statusData ? formatTelemetryEntries(statusData) : []),
    [statusData]
  );

  const cmdSummary = cmdResult
    ? readString(cmdResult, ["message", "summary", "output", "result", "status"])
    : undefined;

  const visionSummary = operateResult
    ? readString(operateResult, [
        "summary",
        "vision_summary",
        "observation",
        "screen_summary",
        "description",
        "message",
        "answer",
        "result",
      ])
    : undefined;

  const executedActions = useMemo(
    () => (operateResult ? formatExecutedActions(operateResult) : []),
    [operateResult]
  );

  return (
    <div className="space-y-4">
      {/* Header status strip */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Cpu className="h-4 w-4 text-zinc-400" />
          <h3 className="text-xs font-medium uppercase tracking-wider text-zinc-300">
            Windows OS Control
          </h3>
        </div>
        {typeof connected === "boolean" && (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-0.5 text-[10px] font-medium uppercase tracking-wider text-zinc-400">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                connected ? "bg-white" : "bg-zinc-600"
              }`}
            />
            {connected ? "Socket Linked" : "HTTP Mode"}
          </span>
        )}
      </div>

      {/* Screen-Vision Operator */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Eye className="h-3.5 w-3.5 text-zinc-400" />
            <span className="text-xs font-medium text-white">
              Screen-Vision Operator
            </span>
          </div>
          {lastInstruction && !operateLoading && (
            <span className="truncate font-mono text-[10px] text-zinc-500">
              last: {lastInstruction}
            </span>
          )}
        </div>

        <form onSubmit={handleOperateSubmit} className="flex items-center gap-2">
          <input
            type="text"
            value={operateInstruction}
            onChange={(e) => setOperateInstruction(e.target.value)}
            placeholder='Describe what to inspect or operate on screen (e.g. "What&#39;s on my screen?")...'
            className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            aria-label="Screen-Vision Operator instruction"
          />
          <button
            type="submit"
            disabled={operateLoading || !operateInstruction.trim()}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
          >
            {operateLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Eye className="h-3.5 w-3.5" />
            )}
            Operate
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[10px] uppercase tracking-wider text-zinc-500">
            Presets:
          </span>
          {SCREEN_OPERATOR_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              disabled={operateLoading}
              onClick={() => {
                setOperateInstruction(preset);
                void runOperateScreen(preset);
              }}
              className="rounded-xl border border-white/[0.1] bg-white/[0.05] px-2.5 py-1 text-[11px] text-zinc-300 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-40"
            >
              {preset}
            </button>
          ))}
        </div>

        {operateError && (
          <div className="flex items-start gap-2 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-zinc-300">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-400" />
            <span>{operateError}</span>
          </div>
        )}

        {operateResult && (
          <div className="space-y-2.5 rounded-xl border border-white/[0.07] bg-black/40 p-3">
            {visionSummary && (
              <div className="space-y-1">
                <div className="flex items-center gap-1.5 text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                  <CheckCircle2 className="h-3 w-3 shrink-0 text-white" />
                  <span>Vision Summary</span>
                </div>
                <p className="whitespace-pre-wrap text-xs leading-relaxed text-zinc-200">
                  {visionSummary}
                </p>
              </div>
            )}

            {executedActions.length > 0 && (
              <div className="space-y-1.5">
                <div className="text-[10px] font-medium uppercase tracking-wider text-zinc-400">
                  Executed Actions ({executedActions.length})
                </div>
                <ul className="space-y-1">
                  {executedActions.map((act, idx) => (
                    <li
                      key={`${act}-${idx}`}
                      className="flex items-start gap-2 rounded-lg border border-white/[0.06] bg-white/[0.02] px-2.5 py-1.5 font-mono text-[11px] text-zinc-300"
                    >
                      <span className="shrink-0 text-zinc-500">{idx + 1}.</span>
                      <span className="break-words">{act}</span>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {!visionSummary && executedActions.length === 0 && (
              <pre className="jarvis-scroll max-h-48 overflow-auto font-mono text-[11px] text-zinc-300">
                {JSON.stringify(operateResult, null, 2)}
              </pre>
            )}
          </div>
        )}
      </section>

      {/* Natural-Language Command Bar */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-3.5 w-3.5 text-zinc-400" />
            <span className="text-xs font-medium text-white">OS Command Bar</span>
          </div>
          {lastCommand && !cmdLoading && (
            <span className="truncate font-mono text-[10px] text-zinc-500">
              last: {lastCommand}
            </span>
          )}
        </div>

        <form onSubmit={handleSubmit} className="flex items-center gap-2">
          <input
            type="text"
            value={command}
            onChange={(e) => setCommand(e.target.value)}
            placeholder='Ask Windows to do something (e.g. "open notepad", "mute volume")...'
            className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            aria-label="Natural-language Windows OS command"
          />
          <button
            type="submit"
            disabled={cmdLoading || !command.trim()}
            className="inline-flex shrink-0 items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
          >
            {cmdLoading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            Run
          </button>
        </form>

        <div className="flex flex-wrap items-center gap-1.5">
          <span className="text-[10px] uppercase tracking-wider text-zinc-500">
            Quick:
          </span>
          {EXAMPLE_COMMANDS.map((example) => (
            <button
              key={example}
              type="button"
              disabled={cmdLoading}
              onClick={() => {
                setCommand(example);
                void runCommand(example);
              }}
              className="rounded-xl border border-white/[0.1] bg-white/[0.05] px-2.5 py-1 text-[11px] text-zinc-300 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-40"
            >
              {example}
            </button>
          ))}
        </div>

        {cmdError && (
          <div className="flex items-start gap-2 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-zinc-300">
            <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-zinc-400" />
            <span>{cmdError}</span>
          </div>
        )}

        {cmdResult && (
          <div className="space-y-2">
            {cmdSummary && (
              <div className="flex items-center gap-1.5 text-[11px] text-zinc-300">
                <CheckCircle2 className="h-3.5 w-3.5 shrink-0 text-white" />
                <span className="truncate">{cmdSummary}</span>
              </div>
            )}
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {JSON.stringify(cmdResult, null, 2)}
            </pre>
          </div>
        )}
      </section>

      {/* System Status Telemetry */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Activity className="h-3.5 w-3.5 text-zinc-400" />
            <span className="text-xs font-medium text-white">System Status</span>
          </div>
          <button
            type="button"
            onClick={() => void loadStatus()}
            disabled={statusLoading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
          >
            <RefreshCw
              className={`h-3 w-3 ${statusLoading ? "animate-spin" : ""}`}
            />
            Refresh
          </button>
        </div>

        {statusLoading && !statusData ? (
          <div className="flex items-center gap-2 py-4 text-xs text-zinc-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Reading system telemetry...
          </div>
        ) : statusError ? (
          <p className="rounded-xl border border-white/[0.08] bg-black/40 px-3 py-2 text-xs text-zinc-400">
            {statusError}
          </p>
        ) : statusData ? (
          <div className="space-y-3">
            {telemetryEntries.length > 0 && (
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {telemetryEntries.map((entry) => (
                  <div
                    key={entry.label}
                    className="rounded-xl border border-white/[0.06] bg-black/40 px-3 py-2"
                  >
                    <div className="truncate text-[10px] uppercase tracking-wider text-zinc-500">
                      {entry.label}
                    </div>
                    <div className="mt-0.5 truncate font-mono text-xs text-white">
                      {entry.value}
                    </div>
                  </div>
                ))}
              </div>
            )}
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {JSON.stringify(statusData, null, 2)}
            </pre>
          </div>
        ) : (
          <p className="py-3 text-xs text-zinc-500">No telemetry reported.</p>
        )}
      </section>

      {/* Installed Apps & Open Windows */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* Installed Apps Grid */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <LayoutGrid className="h-3.5 w-3.5 text-zinc-400" />
              <span className="text-xs font-medium text-white">
                Installed Apps
              </span>
              <span className="rounded-full bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] text-zinc-400">
                {filteredApps.length}
              </span>
            </div>
            <button
              type="button"
              onClick={() => void loadApps(true)}
              disabled={appsLoading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
            >
              <RefreshCw
                className={`h-3 w-3 ${appsLoading ? "animate-spin" : ""}`}
              />
              Refresh
            </button>
          </div>

          <div className="relative">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              value={appSearch}
              onChange={(e) => setAppSearch(e.target.value)}
              placeholder="Filter installed apps..."
              className="w-full rounded-xl border border-white/[0.1] bg-black/40 py-2 pl-8 pr-3 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              aria-label="Filter installed apps"
            />
          </div>

          {appsLoading && apps.length === 0 ? (
            <div className="flex items-center gap-2 py-6 text-xs text-zinc-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Scanning installed apps...
            </div>
          ) : appsError ? (
            <p className="rounded-xl border border-white/[0.08] bg-black/40 px-3 py-2 text-xs text-zinc-400">
              {appsError}
            </p>
          ) : filteredApps.length === 0 ? (
            <p className="py-6 text-center text-xs text-zinc-500">
              {apps.length === 0
                ? "No installed apps returned."
                : "No apps match your filter."}
            </p>
          ) : (
            <div className="jarvis-scroll grid max-h-64 grid-cols-2 gap-2 overflow-y-auto pr-1">
              {filteredApps.map((app, index) => {
                const name = getAppName(app, index);
                const meta = getAppMeta(app);
                const isLaunching = launchingApp === name;
                return (
                  <button
                    key={`${name}-${index}`}
                    type="button"
                    disabled={cmdLoading}
                    onClick={() => void handleAppClick(name)}
                    className="group flex flex-col items-start rounded-xl border border-white/[0.07] bg-black/40 px-3 py-2 text-left transition-colors hover:border-white/20 hover:bg-white/[0.06] disabled:opacity-45"
                  >
                    <div className="flex w-full items-center justify-between gap-2">
                      <span className="truncate text-xs font-medium text-zinc-200 group-hover:text-white">
                        {name}
                      </span>
                      {isLaunching && (
                        <Loader2 className="h-3 w-3 shrink-0 animate-spin text-zinc-400" />
                      )}
                    </div>
                    {meta && (
                      <span className="mt-0.5 w-full truncate text-[10px] text-zinc-500">
                        {meta}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          )}
        </section>

        {/* Open Windows Manager */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <AppWindow className="h-3.5 w-3.5 text-zinc-400" />
              <span className="text-xs font-medium text-white">
                Open Windows
              </span>
              <span className="rounded-full bg-white/[0.06] px-2 py-0.5 font-mono text-[10px] text-zinc-400">
                {windowsList.length}
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() =>
                  void handleWindowAction("minimize_all", undefined, undefined, "desktop-minimize_all")
                }
                disabled={windowActionKey !== null}
                className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-2.5 py-1.5 text-[11px] text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                title="Minimize all windows"
              >
                <Minimize2 className="h-3 w-3" />
                Minimize All
              </button>
              <button
                type="button"
                onClick={() =>
                  void handleWindowAction("prev_desktop", undefined, undefined, "desktop-prev_desktop")
                }
                disabled={windowActionKey !== null}
                className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-2.5 py-1.5 text-[11px] text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                title="Switch to previous virtual desktop"
              >
                <ChevronLeft className="h-3 w-3" />
                Prev Desktop
              </button>
              <button
                type="button"
                onClick={() =>
                  void handleWindowAction("next_desktop", undefined, undefined, "desktop-next_desktop")
                }
                disabled={windowActionKey !== null}
                className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-2.5 py-1.5 text-[11px] text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                title="Switch to next virtual desktop"
              >
                Next Desktop
                <ChevronRight className="h-3 w-3" />
              </button>
              <button
                type="button"
                onClick={() => void loadWindows()}
                disabled={windowsLoading}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
              >
                <RefreshCw
                  className={`h-3 w-3 ${windowsLoading ? "animate-spin" : ""}`}
                />
                Refresh
              </button>
            </div>
          </div>

          {windowsLoading && windowsList.length === 0 ? (
            <div className="flex items-center gap-2 py-6 text-xs text-zinc-500">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Enumerating open windows...
            </div>
          ) : windowsError ? (
            <p className="rounded-xl border border-white/[0.08] bg-black/40 px-3 py-2 text-xs text-zinc-400">
              {windowsError}
            </p>
          ) : windowsList.length === 0 ? (
            <p className="py-6 text-center text-xs text-zinc-500">
              No open windows reported.
            </p>
          ) : (
            <ul className="jarvis-scroll max-h-72 space-y-1.5 overflow-y-auto pr-1">
              {windowsList.map((win, index) => {
                const title = getWindowTitle(win, index);
                const meta = getWindowMeta(win);
                const hwnd = getWindowHwnd(win);
                const rowId = `${hwnd ?? title}-${index}`;
                return (
                  <li
                    key={rowId}
                    className="space-y-2 rounded-xl border border-white/[0.07] bg-black/40 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="truncate text-xs text-zinc-200">{title}</div>
                      {meta && (
                        <div className="mt-0.5 truncate font-mono text-[10px] text-zinc-500">
                          {meta}
                        </div>
                      )}
                    </div>
                    <div className="flex flex-wrap items-center gap-1">
                      {WINDOW_ROW_ACTIONS.map(({ label, action }) => {
                        const actionKey = `${rowId}-${action}`;
                        const isBusy = windowActionKey === actionKey;
                        const isClose = action === "close";
                        return (
                          <button
                            key={action}
                            type="button"
                            disabled={windowActionKey !== null}
                            onClick={() =>
                              void handleWindowAction(action, title, hwnd, actionKey)
                            }
                            className={`inline-flex items-center gap-1 rounded-lg border px-2 py-0.5 text-[10px] font-medium transition-colors disabled:opacity-40 ${
                              isClose
                                ? "border-white/[0.12] bg-white/[0.04] text-zinc-300 hover:border-red-400/40 hover:bg-red-500/15 hover:text-red-200"
                                : "border-white/[0.08] bg-white/[0.04] text-zinc-300 hover:border-white/20 hover:bg-white/10 hover:text-white"
                            }`}
                          >
                            {isBusy && <Loader2 className="h-2.5 w-2.5 animate-spin" />}
                            {label}
                          </button>
                        );
                      })}
                    </div>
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
