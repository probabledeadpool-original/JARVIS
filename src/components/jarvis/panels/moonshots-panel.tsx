"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  Activity,
  CalendarClock,
  ClipboardList,
  EyeOff,
  Loader2,
  Mic,
  Play,
  Plus,
  RefreshCw,
  Rocket,
  Search,
  Smartphone,
  Square,
  Wrench,
  Zap,
} from "lucide-react";
import { jarvisApi } from "@/lib/jarvis/backend-client";

export interface MoonshotsPanelProps {
  connected?: boolean;
}

type MoonshotTab =
  | "skill-forge"
  | "routines"
  | "sprint"
  | "meeting"
  | "phone"
  | "focus"
  | "pulse"
  | "clipboard";

const TABS: Array<{
  id: MoonshotTab;
  label: string;
  icon: React.ComponentType<{ className?: string }>;
}> = [
  { id: "skill-forge", label: "Skill Forge", icon: Wrench },
  { id: "routines", label: "Routines", icon: CalendarClock },
  { id: "sprint", label: "Sprint", icon: Rocket },
  { id: "meeting", label: "Meeting", icon: Mic },
  { id: "phone", label: "Phone", icon: Smartphone },
  { id: "focus", label: "Focus", icon: EyeOff },
  { id: "pulse", label: "Pulse", icon: Activity },
  { id: "clipboard", label: "Clipboard", icon: ClipboardList },
];

const CARD_CLS = "rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4";
const INPUT_CLS =
  "w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25";
const PRIMARY_BTN_CLS =
  "inline-flex items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35";
const SECONDARY_BTN_CLS =
  "inline-flex items-center justify-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 transition-colors hover:bg-white/10 hover:text-white disabled:opacity-35";
const PRE_CLS =
  "jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300";

function formatJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

function ErrorBanner({ message }: { message: string | null }) {
  if (!message) return null;
  return (
    <div className="rounded-xl border border-white/[0.14] bg-white/[0.04] px-3 py-2 text-xs text-zinc-200">
      <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-400">
        Error:{" "}
      </span>
      {message}
    </div>
  );
}

function OutputPreview({
  title = "Output",
  data,
}: {
  title?: string;
  data: unknown;
}) {
  if (data === null || data === undefined) return null;
  return (
    <div className="space-y-1.5">
      <p className="text-[10px] font-medium uppercase tracking-wider text-zinc-500">
        {title}
      </p>
      <pre className={PRE_CLS}>{formatJson(data)}</pre>
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 1. Skill Forge                                                             */
/* -------------------------------------------------------------------------- */
function SkillForgeTab() {
  const [tools, setTools] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(false);
  const [forging, setForging] = useState(false);
  const [executing, setExecuting] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [targetUrl, setTargetUrl] = useState("");
  const [code, setCode] = useState("");
  const [execParams, setExecParams] = useState("{}");

  const loadTools = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await jarvisApi.listTools();
      if (!res.ok) {
        setError(res.error ?? "Failed to list tools");
        return;
      }
      setTools(res.data?.tools ?? []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadTools();
  }, [loadTools]);

  const handleForge = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim()) {
      setError("Tool name is required.");
      return;
    }
    setForging(true);
    setError(null);
    try {
      const res = await jarvisApi.forgeTool({
        name: name.trim(),
        description: description.trim() || undefined,
        target_url: targetUrl.trim() || undefined,
        code: code.trim() || undefined,
      });
      if (!res.ok) {
        setError(res.error ?? "Failed to forge tool");
        return;
      }
      setOutput(res.data);
      setName("");
      setDescription("");
      setTargetUrl("");
      setCode("");
      await loadTools();
    } finally {
      setForging(false);
    }
  };

  const handleExecute = async (toolName: string) => {
    setError(null);
    let parsed: Record<string, unknown> = {};
    if (execParams.trim()) {
      try {
        const candidate: unknown = JSON.parse(execParams);
        if (candidate && typeof candidate === "object" && !Array.isArray(candidate)) {
          parsed = candidate as Record<string, unknown>;
        } else {
          setError("Execute params must be a JSON object.");
          return;
        }
      } catch {
        setError("Execute params contain invalid JSON.");
        return;
      }
    }
    setExecuting(toolName);
    try {
      const res = await jarvisApi.executeTool(toolName, parsed);
      if (!res.ok) {
        setError(res.error ?? `Failed to execute ${toolName}`);
        return;
      }
      setOutput(res.data);
    } finally {
      setExecuting(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <div className="mb-3 flex items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-white">Forge Tool</h3>
            <p className="text-[11px] text-zinc-500">
              Create and register a dynamic tool endpoint or script.
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadTools()}
            disabled={loading}
            className={SECONDARY_BTN_CLS}
          >
            {loading ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <RefreshCw className="h-3.5 w-3.5" />
            )}
            Refresh
          </button>
        </div>
        <form onSubmit={(e) => void handleForge(e)} className="space-y-2.5">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Tool name (e.g. fetch_pr_status)"
              className={INPUT_CLS}
            />
            <input
              type="text"
              value={targetUrl}
              onChange={(e) => setTargetUrl(e.target.value)}
              placeholder="Target URL (optional)"
              className={INPUT_CLS}
            />
          </div>
          <input
            type="text"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            placeholder="Description"
            className={INPUT_CLS}
          />
          <textarea
            value={code}
            onChange={(e) => setCode(e.target.value)}
            placeholder="Optional Python implementation code..."
            rows={3}
            className={`${INPUT_CLS} font-mono`}
          />
          <div className="flex justify-end">
            <button type="submit" disabled={forging} className={PRIMARY_BTN_CLS}>
              {forging ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Forge Tool
            </button>
          </div>
        </form>
      </div>

      <ErrorBanner message={error} />

      <div className={CARD_CLS}>
        <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <h3 className="text-xs font-medium text-white">
            Registered Tools ({tools.length})
          </h3>
          <input
            type="text"
            value={execParams}
            onChange={(e) => setExecParams(e.target.value)}
            placeholder='Params JSON (e.g. {"id": 1})'
            className={`${INPUT_CLS} font-mono sm:w-64`}
          />
        </div>

        {loading && tools.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-xs text-zinc-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Loading tools...
          </div>
        ) : tools.length === 0 ? (
          <p className="py-4 text-xs text-zinc-500">
            No forged tools registered yet.
          </p>
        ) : (
          <div className="space-y-2">
            {tools.map((tool, idx) => {
              const toolName = String(tool.name ?? `tool_${idx}`);
              const toolDesc = tool.description ? String(tool.description) : "";
              const toolUrl = tool.target_url ? String(tool.target_url) : "";
              return (
                <div
                  key={`${toolName}-${idx}`}
                  className="flex flex-col justify-between gap-2 rounded-xl border border-white/[0.06] bg-black/30 p-3 sm:flex-row sm:items-center"
                >
                  <div className="min-w-0">
                    <p className="truncate font-mono text-xs text-white">
                      {toolName}
                    </p>
                    {toolDesc ? (
                      <p className="truncate text-[11px] text-zinc-400">
                        {toolDesc}
                      </p>
                    ) : null}
                    {toolUrl ? (
                      <p className="truncate font-mono text-[10px] text-zinc-500">
                        {toolUrl}
                      </p>
                    ) : null}
                  </div>
                  <button
                    type="button"
                    disabled={executing === toolName}
                    onClick={() => void handleExecute(toolName)}
                    className={SECONDARY_BTN_CLS}
                  >
                    {executing === toolName ? (
                      <Loader2 className="h-3 w-3 animate-spin" />
                    ) : (
                      <Play className="h-3 w-3" />
                    )}
                    Execute
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      <OutputPreview title="Skill Forge Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 2. Routines                                                                */
/* -------------------------------------------------------------------------- */
function RoutinesTab() {
  const [routines, setRoutines] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [precomputing, setPrecomputing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const [title, setTitle] = useState("");
  const [cronOrTime, setCronOrTime] = useState("08:00");
  const [actionType, setActionType] = useState("briefing");

  const loadRoutines = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await jarvisApi.listRoutines();
      if (!res.ok) {
        setError(res.error ?? "Failed to list routines");
        return;
      }
      setRoutines(res.data?.routines ?? []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRoutines();
  }, [loadRoutines]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !cronOrTime.trim() || !actionType.trim()) {
      setError("Title, schedule, and action type are required.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const res = await jarvisApi.createRoutine({
        title: title.trim(),
        cron_or_time: cronOrTime.trim(),
        action_type: actionType.trim(),
      });
      if (!res.ok) {
        setError(res.error ?? "Failed to create routine");
        return;
      }
      setOutput(res.data);
      setTitle("");
      await loadRoutines();
    } finally {
      setCreating(false);
    }
  };

  const handlePrecompute = async () => {
    setPrecomputing(true);
    setError(null);
    try {
      const res = await jarvisApi.precomputeRoutines();
      if (!res.ok) {
        setError(res.error ?? "Failed to precompute routines");
        return;
      }
      setOutput(res.data);
    } finally {
      setPrecomputing(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-white">Create Routine</h3>
            <p className="text-[11px] text-zinc-500">
              Schedule recurring briefings or autonomous checks.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => void handlePrecompute()}
              disabled={precomputing}
              className={SECONDARY_BTN_CLS}
            >
              {precomputing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Zap className="h-3.5 w-3.5" />
              )}
              Precompute
            </button>
            <button
              type="button"
              onClick={() => void loadRoutines()}
              disabled={loading}
              className={SECONDARY_BTN_CLS}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              />
            </button>
          </div>
        </div>
        <form onSubmit={(e) => void handleCreate(e)} className="space-y-2.5">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-3">
            <input
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Routine title"
              className={INPUT_CLS}
            />
            <input
              type="text"
              value={cronOrTime}
              onChange={(e) => setCronOrTime(e.target.value)}
              placeholder="08:00 or 0 8 * * *"
              className={`${INPUT_CLS} font-mono`}
            />
            <input
              type="text"
              value={actionType}
              onChange={(e) => setActionType(e.target.value)}
              placeholder="Action type (e.g. briefing)"
              className={INPUT_CLS}
            />
          </div>
          <div className="flex justify-end">
            <button type="submit" disabled={creating} className={PRIMARY_BTN_CLS}>
              {creating ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Add Routine
            </button>
          </div>
        </form>
      </div>

      <ErrorBanner message={error} />

      <div className={CARD_CLS}>
        <h3 className="mb-3 text-xs font-medium text-white">
          Scheduled Routines ({routines.length})
        </h3>
        {loading && routines.length === 0 ? (
          <div className="flex items-center gap-2 py-4 text-xs text-zinc-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Loading routines...
          </div>
        ) : routines.length === 0 ? (
          <p className="py-3 text-xs text-zinc-500">No routines configured.</p>
        ) : (
          <div className="space-y-2">
            {routines.map((r, idx) => (
              <div
                key={`${String(r.id ?? r.title ?? idx)}-${idx}`}
                className="flex items-center justify-between gap-3 rounded-xl border border-white/[0.06] bg-black/30 p-3"
              >
                <div className="min-w-0">
                  <p className="truncate text-xs text-white">
                    {String(r.title ?? "Untitled Routine")}
                  </p>
                  <p className="font-mono text-[10px] text-zinc-500">
                    {String(r.cron_or_time ?? "—")} · {String(r.action_type ?? "—")}
                  </p>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      <OutputPreview title="Routines Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 3. Sprint                                                                  */
/* -------------------------------------------------------------------------- */
function SprintTab() {
  const [goal, setGoal] = useState("");
  const [maxIterations, setMaxIterations] = useState("5");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const handleStart = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!goal.trim()) {
      setError("Sprint goal is required.");
      return;
    }
    const parsed = Number.parseInt(maxIterations, 10);
    const iterations = Number.isFinite(parsed) && parsed > 0 ? parsed : 5;
    setRunning(true);
    setError(null);
    try {
      const res = await jarvisApi.startSprint(goal.trim(), iterations);
      if (!res.ok) {
        setError(res.error ?? "Failed to start sprint");
        return;
      }
      setOutput(res.data);
    } finally {
      setRunning(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <h3 className="text-xs font-medium text-white">Autonomous Sprint</h3>
        <p className="mb-3 text-[11px] text-zinc-500">
          Launch a goal-directed iterative execution sprint.
        </p>
        <form onSubmit={(e) => void handleStart(e)} className="space-y-2.5">
          <textarea
            value={goal}
            onChange={(e) => setGoal(e.target.value)}
            placeholder="Describe the sprint goal..."
            rows={3}
            className={INPUT_CLS}
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label className="flex items-center gap-2 text-xs text-zinc-400">
              <span>Max iterations</span>
              <input
                type="number"
                min={1}
                max={50}
                value={maxIterations}
                onChange={(e) => setMaxIterations(e.target.value)}
                className="w-20 rounded-xl border border-white/[0.1] bg-black/40 px-2.5 py-1.5 font-mono text-xs text-white outline-none focus:border-white/25"
              />
            </label>
            <button type="submit" disabled={running} className={PRIMARY_BTN_CLS}>
              {running ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Rocket className="h-3.5 w-3.5" />
              )}
              Start Sprint
            </button>
          </div>
        </form>
      </div>

      <ErrorBanner message={error} />
      <OutputPreview title="Sprint Response" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 4. Meeting                                                                 */
/* -------------------------------------------------------------------------- */
function MeetingTab() {
  const [title, setTitle] = useState("Live Session");
  const [speaker, setSpeaker] = useState("Host");
  const [text, setText] = useState("");
  const [active, setActive] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const handleStart = async () => {
    setBusy("start");
    setError(null);
    try {
      const res = await jarvisApi.meetingStart(title.trim() || "Live Session");
      if (!res.ok) {
        setError(res.error ?? "Failed to start meeting");
        return;
      }
      setActive(true);
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  const handleChunk = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!speaker.trim() || !text.trim()) {
      setError("Speaker and transcript text are required.");
      return;
    }
    setBusy("chunk");
    setError(null);
    try {
      const res = await jarvisApi.meetingChunk(speaker.trim(), text.trim());
      if (!res.ok) {
        setError(res.error ?? "Failed to send meeting chunk");
        return;
      }
      setText("");
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  const handleStop = async () => {
    setBusy("stop");
    setError(null);
    try {
      const res = await jarvisApi.meetingStop();
      if (!res.ok) {
        setError(res.error ?? "Failed to stop meeting");
        return;
      }
      setActive(false);
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-white">Meeting Scribe</h3>
            <p className="text-[11px] text-zinc-500">
              Capture live speaker chunks and generate closing summaries.
            </p>
          </div>
          <span className="rounded-full border border-white/[0.1] bg-white/[0.04] px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-zinc-300">
            {active ? "Active" : "Idle"}
          </span>
        </div>

        <div className="mb-3 flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="Meeting title"
            className={INPUT_CLS}
          />
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void handleStart()}
            className={PRIMARY_BTN_CLS}
          >
            {busy === "start" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Play className="h-3.5 w-3.5" />
            )}
            Start
          </button>
          <button
            type="button"
            disabled={busy !== null}
            onClick={() => void handleStop()}
            className={SECONDARY_BTN_CLS}
          >
            {busy === "stop" ? (
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
            ) : (
              <Square className="h-3.5 w-3.5" />
            )}
            Stop
          </button>
        </div>

        <form onSubmit={(e) => void handleChunk(e)} className="space-y-2.5">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-4">
            <input
              type="text"
              value={speaker}
              onChange={(e) => setSpeaker(e.target.value)}
              placeholder="Speaker"
              className={INPUT_CLS}
            />
            <input
              type="text"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Transcript chunk text..."
              className={`${INPUT_CLS} sm:col-span-3`}
            />
          </div>
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={busy !== null}
              className={SECONDARY_BTN_CLS}
            >
              {busy === "chunk" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Ingest Chunk
            </button>
          </div>
        </form>
      </div>

      <ErrorBanner message={error} />
      <OutputPreview title="Meeting Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 5. Phone                                                                   */
/* -------------------------------------------------------------------------- */
function PhoneTab() {
  const [appName, setAppName] = useState("");
  const [notifyTitle, setNotifyTitle] = useState("");
  const [notifyBody, setNotifyBody] = useState("");
  const [sender, setSender] = useState("");

  const [rtspUrl, setRtspUrl] = useState("");
  const [camLabel, setCamLabel] = useState("CAM 2");

  const [command, setCommand] = useState("");

  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const handleNotify = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!appName.trim()) {
      setError("App name is required for phone notifications.");
      return;
    }
    setBusy("notify");
    setError(null);
    try {
      const res = await jarvisApi.phoneNotify({
        app_name: appName.trim(),
        title: notifyTitle.trim() || undefined,
        body: notifyBody.trim() || undefined,
        sender: sender.trim() || undefined,
      });
      if (!res.ok) {
        setError(res.error ?? "Failed to relay notification");
        return;
      }
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  const handleCamera = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!rtspUrl.trim()) {
      setError("RTSP URL is required.");
      return;
    }
    setBusy("camera");
    setError(null);
    try {
      const res = await jarvisApi.phoneCamera(
        rtspUrl.trim(),
        camLabel.trim() || "CAM 2"
      );
      if (!res.ok) {
        setError(res.error ?? "Failed to register phone camera");
        return;
      }
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  const handleCommand = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!command.trim()) {
      setError("Command is required.");
      return;
    }
    setBusy("command");
    setError(null);
    try {
      const res = await jarvisApi.phoneCommand(command.trim());
      if (!res.ok) {
        setError(res.error ?? "Failed to send phone command");
        return;
      }
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <h3 className="mb-2.5 text-xs font-medium text-white">
          Relay Notification
        </h3>
        <form onSubmit={(e) => void handleNotify(e)} className="space-y-2.5">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input
              type="text"
              value={appName}
              onChange={(e) => setAppName(e.target.value)}
              placeholder="App name (e.g. Slack)"
              className={INPUT_CLS}
            />
            <input
              type="text"
              value={sender}
              onChange={(e) => setSender(e.target.value)}
              placeholder="Sender (optional)"
              className={INPUT_CLS}
            />
          </div>
          <input
            type="text"
            value={notifyTitle}
            onChange={(e) => setNotifyTitle(e.target.value)}
            placeholder="Title"
            className={INPUT_CLS}
          />
          <input
            type="text"
            value={notifyBody}
            onChange={(e) => setNotifyBody(e.target.value)}
            placeholder="Body"
            className={INPUT_CLS}
          />
          <div className="flex justify-end">
            <button
              type="submit"
              disabled={busy !== null}
              className={PRIMARY_BTN_CLS}
            >
              {busy === "notify" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : null}
              Push Notification
            </button>
          </div>
        </form>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className={CARD_CLS}>
          <h3 className="mb-2.5 text-xs font-medium text-white">
            Phone Camera (RTSP)
          </h3>
          <form onSubmit={(e) => void handleCamera(e)} className="space-y-2.5">
            <input
              type="text"
              value={rtspUrl}
              onChange={(e) => setRtspUrl(e.target.value)}
              placeholder="rtsp://192.168.1.5:8554/stream"
              className={`${INPUT_CLS} font-mono`}
            />
            <input
              type="text"
              value={camLabel}
              onChange={(e) => setCamLabel(e.target.value)}
              placeholder="Label (e.g. CAM 2)"
              className={INPUT_CLS}
            />
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={busy !== null}
                className={SECONDARY_BTN_CLS}
              >
                {busy === "camera" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : null}
                Register Camera
              </button>
            </div>
          </form>
        </div>

        <div className={CARD_CLS}>
          <h3 className="mb-2.5 text-xs font-medium text-white">
            Phone Command
          </h3>
          <form onSubmit={(e) => void handleCommand(e)} className="space-y-2.5">
            <input
              type="text"
              value={command}
              onChange={(e) => setCommand(e.target.value)}
              placeholder="Command (e.g. ring, status, battery)"
              className={`${INPUT_CLS} font-mono`}
            />
            <div className="flex justify-end">
              <button
                type="submit"
                disabled={busy !== null}
                className={SECONDARY_BTN_CLS}
              >
                {busy === "command" ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : null}
                Send Command
              </button>
            </div>
          </form>
        </div>
      </div>

      <ErrorBanner message={error} />
      <OutputPreview title="Phone Bridge Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 6. Focus                                                                   */
/* -------------------------------------------------------------------------- */
function FocusTab() {
  const [active, setActive] = useState(false);
  const [reason, setReason] = useState("deep_work");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const handleToggle = async (next: boolean) => {
    setBusy("toggle");
    setError(null);
    try {
      const res = await jarvisApi.setFocus(
        next,
        reason.trim() || "deep_work"
      );
      if (!res.ok) {
        setError(res.error ?? "Failed to update focus mode");
        return;
      }
      setActive(next);
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  const handleFlush = async () => {
    setBusy("flush");
    setError(null);
    try {
      const res = await jarvisApi.flushFocus();
      if (!res.ok) {
        setError(res.error ?? "Failed to flush queued focus items");
        return;
      }
      setOutput(res.data);
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-white">Focus Shield</h3>
            <p className="text-[11px] text-zinc-500">
              Suppress low-priority interruptions and flush queued notifications later.
            </p>
          </div>
          <span className="rounded-full border border-white/[0.1] bg-white/[0.04] px-2.5 py-0.5 font-mono text-[10px] uppercase tracking-wider text-zinc-300">
            {active ? "Focus On" : "Focus Off"}
          </span>
        </div>

        <div className="space-y-3">
          <input
            type="text"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="Reason (e.g. deep_work)"
            className={INPUT_CLS}
          />
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleToggle(!active)}
              className={PRIMARY_BTN_CLS}
            >
              {busy === "toggle" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <EyeOff className="h-3.5 w-3.5" />
              )}
              {active ? "Disable Focus" : "Enable Focus"}
            </button>
            <button
              type="button"
              disabled={busy !== null}
              onClick={() => void handleFlush()}
              className={SECONDARY_BTN_CLS}
            >
              {busy === "flush" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <RefreshCw className="h-3.5 w-3.5" />
              )}
              Flush Queue
            </button>
          </div>
        </div>
      </div>

      <ErrorBanner message={error} />
      <OutputPreview title="Focus Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 7. Pulse                                                                   */
/* -------------------------------------------------------------------------- */
function PulseTab() {
  const [rules, setRules] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(false);
  const [creating, setCreating] = useState(false);
  const [polling, setPolling] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const [name, setName] = useState("");
  const [kind, setKind] = useState("http");
  const [target, setTarget] = useState("");
  const [condition, setCondition] = useState("");

  const loadRules = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await jarvisApi.listPulseRules();
      if (!res.ok) {
        setError(res.error ?? "Failed to list pulse rules");
        return;
      }
      setRules(res.data?.rules ?? []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadRules();
  }, [loadRules]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!name.trim() || !kind.trim() || !target.trim() || !condition.trim()) {
      setError("Name, kind, target, and condition are required.");
      return;
    }
    setCreating(true);
    setError(null);
    try {
      const res = await jarvisApi.createPulseRule({
        name: name.trim(),
        kind: kind.trim(),
        target: target.trim(),
        condition: condition.trim(),
      });
      if (!res.ok) {
        setError(res.error ?? "Failed to create pulse rule");
        return;
      }
      setOutput(res.data);
      setName("");
      setTarget("");
      setCondition("");
      await loadRules();
    } finally {
      setCreating(false);
    }
  };

  const handlePoll = async () => {
    setPolling(true);
    setError(null);
    try {
      const res = await jarvisApi.pollPulseRules();
      if (!res.ok) {
        setError(res.error ?? "Failed to poll pulse rules");
        return;
      }
      setOutput(res.data);
    } finally {
      setPolling(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h3 className="text-xs font-medium text-white">Pulse Rules</h3>
            <p className="text-[11px] text-zinc-500">
              Monitor external conditions and trigger alerts on match.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={polling}
              onClick={() => void handlePoll()}
              className={SECONDARY_BTN_CLS}
            >
              {polling ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Activity className="h-3.5 w-3.5" />
              )}
              Poll Now
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => void loadRules()}
              className={SECONDARY_BTN_CLS}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              />
            </button>
          </div>
        </div>
        <form onSubmit={(e) => void handleCreate(e)} className="space-y-2.5">
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <input
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Rule name"
              className={INPUT_CLS}
            />
            <input
              type="text"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
              placeholder="Kind (e.g. http, crypto, rss)"
              className={INPUT_CLS}
            />
            <input
              type="text"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder="Target URL or symbol"
              className={`${INPUT_CLS} font-mono`}
            />
            <input
              type="text"
              value={condition}
              onChange={(e) => setCondition(e.target.value)}
              placeholder="Condition (e.g. status != 200)"
              className={`${INPUT_CLS} font-mono`}
            />
          </div>
          <div className="flex justify-end">
            <button type="submit" disabled={creating} className={PRIMARY_BTN_CLS}>
              {creating ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Add Rule
            </button>
          </div>
        </form>
      </div>

      <ErrorBanner message={error} />

      <div className={CARD_CLS}>
        <h3 className="mb-3 text-xs font-medium text-white">
          Active Rules ({rules.length})
        </h3>
        {loading && rules.length === 0 ? (
          <div className="flex items-center gap-2 py-4 text-xs text-zinc-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Loading rules...
          </div>
        ) : rules.length === 0 ? (
          <p className="py-3 text-xs text-zinc-500">No pulse rules created yet.</p>
        ) : (
          <div className="space-y-2">
            {rules.map((rule, idx) => (
              <div
                key={`${String(rule.id ?? rule.name ?? idx)}-${idx}`}
                className="rounded-xl border border-white/[0.06] bg-black/30 p-3"
              >
                <p className="text-xs text-white">
                  {String(rule.name ?? "Unnamed Rule")}
                </p>
                <p className="font-mono text-[10px] text-zinc-500">
                  {String(rule.kind ?? "—")} · {String(rule.target ?? "—")} ·{" "}
                  {String(rule.condition ?? "—")}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      <OutputPreview title="Pulse Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* 8. Clipboard                                                               */
/* -------------------------------------------------------------------------- */
function ClipboardTab() {
  const [items, setItems] = useState<Array<Record<string, unknown>>>([]);
  const [loading, setLoading] = useState(false);
  const [capturing, setCapturing] = useState(false);
  const [searching, setSearching] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [output, setOutput] = useState<unknown>(null);

  const [content, setContent] = useState("");
  const [kind, setKind] = useState("text");
  const [query, setQuery] = useState("");

  const loadClipboard = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await jarvisApi.listClipboard(50);
      if (!res.ok) {
        setError(res.error ?? "Failed to list clipboard items");
        return;
      }
      setItems(res.data?.items ?? []);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadClipboard();
  }, [loadClipboard]);

  const handleCapture = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!content.trim()) {
      setError("Clipboard content is required.");
      return;
    }
    setCapturing(true);
    setError(null);
    try {
      const res = await jarvisApi.captureClipboard(
        content.trim(),
        kind.trim() || undefined
      );
      if (!res.ok) {
        setError(res.error ?? "Failed to capture clipboard item");
        return;
      }
      setOutput(res.data);
      setContent("");
      await loadClipboard();
    } finally {
      setCapturing(false);
    }
  };

  const handleSearch = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!query.trim()) {
      await loadClipboard();
      return;
    }
    setSearching(true);
    setError(null);
    try {
      const res = await jarvisApi.searchClipboard(query.trim(), 10);
      if (!res.ok) {
        setError(res.error ?? "Failed to search clipboard");
        return;
      }
      const found = res.data?.items ?? [];
      setItems(found);
      setOutput(res.data);
    } finally {
      setSearching(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className={CARD_CLS}>
        <h3 className="mb-2.5 text-xs font-medium text-white">
          Capture Clipboard Entry
        </h3>
        <form onSubmit={(e) => void handleCapture(e)} className="space-y-2.5">
          <textarea
            value={content}
            onChange={(e) => setContent(e.target.value)}
            placeholder="Paste snippet, URL, or note..."
            rows={2}
            className={INPUT_CLS}
          />
          <div className="flex flex-wrap items-center justify-between gap-2">
            <input
              type="text"
              value={kind}
              onChange={(e) => setKind(e.target.value)}
              placeholder="Kind (e.g. text, code, url)"
              className={`${INPUT_CLS} sm:w-48`}
            />
            <button type="submit" disabled={capturing} className={PRIMARY_BTN_CLS}>
              {capturing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Plus className="h-3.5 w-3.5" />
              )}
              Capture
            </button>
          </div>
        </form>
      </div>

      <ErrorBanner message={error} />

      <div className={CARD_CLS}>
        <div className="mb-3 flex flex-col gap-2 sm:flex-row sm:items-center sm:justify-between">
          <h3 className="text-xs font-medium text-white">
            Clipboard Vault ({items.length})
          </h3>
          <form
            onSubmit={(e) => void handleSearch(e)}
            className="flex items-center gap-2"
          >
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search entries..."
              className={`${INPUT_CLS} sm:w-52`}
            />
            <button
              type="submit"
              disabled={searching}
              className={SECONDARY_BTN_CLS}
            >
              {searching ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Search className="h-3.5 w-3.5" />
              )}
              Search
            </button>
            <button
              type="button"
              disabled={loading}
              onClick={() => {
                setQuery("");
                void loadClipboard();
              }}
              className={SECONDARY_BTN_CLS}
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`}
              />
            </button>
          </form>
        </div>

        {loading && items.length === 0 ? (
          <div className="flex items-center gap-2 py-4 text-xs text-zinc-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Loading clipboard...
          </div>
        ) : items.length === 0 ? (
          <p className="py-3 text-xs text-zinc-500">No clipboard items found.</p>
        ) : (
          <div className="space-y-2">
            {items.map((item, idx) => (
              <div
                key={`${String(item.id ?? idx)}-${idx}`}
                className="rounded-xl border border-white/[0.06] bg-black/30 p-3"
              >
                <div className="mb-1 flex items-center justify-between gap-2">
                  <span className="font-mono text-[10px] uppercase tracking-wider text-zinc-500">
                    {String(item.kind ?? "text")}
                  </span>
                  {item.created_at ? (
                    <span className="font-mono text-[10px] text-zinc-600">
                      {String(item.created_at)}
                    </span>
                  ) : null}
                </div>
                <p className="whitespace-pre-wrap break-words font-mono text-[11px] text-zinc-200">
                  {String(item.content ?? "")}
                </p>
              </div>
            ))}
          </div>
        )}
      </div>

      <OutputPreview title="Clipboard Output" data={output} />
    </div>
  );
}

/* -------------------------------------------------------------------------- */
/* Root Panel                                                                 */
/* -------------------------------------------------------------------------- */
export function MoonshotsPanel({ connected }: MoonshotsPanelProps) {
  const [activeTab, setActiveTab] = useState<MoonshotTab>("skill-forge");

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-sm font-medium text-white">Moonshots</h2>
          <p className="text-[11px] text-zinc-500">
            Experimental autonomous capabilities across 8 subsystems.
          </p>
        </div>
        {connected !== undefined ? (
          <span className="inline-flex items-center gap-1.5 rounded-full border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-zinc-400">
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                connected ? "bg-white" : "bg-zinc-600"
              }`}
            />
            {connected ? "Online" : "Offline"}
          </span>
        ) : null}
      </div>

      <div
        role="tablist"
        aria-label="Moonshot modules"
        className="flex flex-wrap gap-1.5 rounded-2xl border border-white/[0.08] bg-white/[0.02] p-1.5"
      >
        {TABS.map(({ id, label, icon: Icon }) => {
          const isActive = activeTab === id;
          return (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={isActive}
              onClick={() => setActiveTab(id)}
              className={`inline-flex items-center gap-1.5 rounded-xl px-3 py-1.5 text-xs transition-colors ${
                isActive
                  ? "bg-white font-medium text-black"
                  : "text-zinc-400 hover:bg-white/[0.06] hover:text-white"
              }`}
            >
              <Icon className="h-3.5 w-3.5" />
              {label}
            </button>
          );
        })}
      </div>

      <div role="tabpanel">
        {activeTab === "skill-forge" && <SkillForgeTab />}
        {activeTab === "routines" && <RoutinesTab />}
        {activeTab === "sprint" && <SprintTab />}
        {activeTab === "meeting" && <MeetingTab />}
        {activeTab === "phone" && <PhoneTab />}
        {activeTab === "focus" && <FocusTab />}
        {activeTab === "pulse" && <PulseTab />}
        {activeTab === "clipboard" && <ClipboardTab />}
      </div>
    </div>
  );
}
