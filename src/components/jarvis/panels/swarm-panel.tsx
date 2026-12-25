"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Bug,
  Eye,
  GitBranch,
  Loader2,
  Play,
  RefreshCw,
  ShieldAlert,
  Square,
  Trash2,
} from "lucide-react";
import { jarvisApi, type SwarmJobItem } from "@/lib/jarvis/backend-client";

export interface SwarmPanelProps {
  connected?: boolean;
}

function statusBadgeClass(status: string): string {
  const s = status.toLowerCase();
  if (s === "running" || s === "active") {
    return "border-emerald-400/25 bg-emerald-400/10 text-emerald-300";
  }
  if (s === "done" || s === "completed" || s === "succeeded") {
    return "border-white/20 bg-white/10 text-zinc-200";
  }
  if (s === "failed" || s === "error") {
    return "border-rose-400/25 bg-rose-400/10 text-rose-300";
  }
  if (s === "stopped" || s === "cancelled") {
    return "border-amber-400/25 bg-amber-400/10 text-amber-300";
  }
  return "border-white/10 bg-white/[0.04] text-zinc-400";
}

function formatJson(value: unknown): string {
  try {
    return JSON.stringify(value, null, 2);
  } catch {
    return String(value);
  }
}

export function SwarmPanel({ connected }: SwarmPanelProps) {
  // Spawn Swarm state
  const [tasksText, setTasksText] = useState("");
  const [commandTemplate, setCommandTemplate] = useState("");
  const [spawning, setSpawning] = useState(false);
  const [spawnError, setSpawnError] = useState<string | null>(null);
  const [spawnOutput, setSpawnOutput] = useState<unknown>(null);

  // Jobs list state
  const [jobs, setJobs] = useState<SwarmJobItem[]>([]);
  const [jobsLoading, setJobsLoading] = useState(false);
  const [jobsError, setJobsError] = useState<string | null>(null);
  const [jobActionId, setJobActionId] = useState<number | null>(null);

  // Visual QA state
  const [qaUrl, setQaUrl] = useState("http://localhost:3000");
  const [qaLoading, setQaLoading] = useState(false);
  const [qaError, setQaError] = useState<string | null>(null);
  const [qaOutput, setQaOutput] = useState<unknown>(null);

  // Adversarial Critic state
  const [diffText, setDiffText] = useState("");
  const [criticLoading, setCriticLoading] = useState(false);
  const [criticError, setCriticError] = useState<string | null>(null);
  const [criticOutput, setCriticOutput] = useState<unknown>(null);

  // Crash Debugger state
  const [traceText, setTraceText] = useState("");
  const [sourceCommand, setSourceCommand] = useState("npm run dev");
  const [crashLoading, setCrashLoading] = useState(false);
  const [crashError, setCrashError] = useState<string | null>(null);
  const [crashOutput, setCrashOutput] = useState<unknown>(null);

  const loadJobs = useCallback(async () => {
    setJobsLoading(true);
    setJobsError(null);
    const res = await jarvisApi.listSwarmJobs();
    if (res.ok && res.data) {
      setJobs(Array.isArray(res.data.jobs) ? res.data.jobs : []);
    } else {
      setJobsError(res.error || "Failed to load swarm jobs");
    }
    setJobsLoading(false);
  }, []);

  useEffect(() => {
    void loadJobs();
  }, [loadJobs, connected]);

  const handleSpawn = async () => {
    const tasks = tasksText
      .split(/\r?\n/)
      .map((line) => line.trim())
      .filter(Boolean);

    if (tasks.length === 0) {
      setSpawnError("Enter at least one task (one per line).");
      return;
    }

    setSpawning(true);
    setSpawnError(null);
    setSpawnOutput(null);

    const res = await jarvisApi.spawnSwarm(
      tasks,
      commandTemplate.trim() || undefined
    );
    if (res.ok && res.data) {
      setSpawnOutput(res.data);
      setTasksText("");
      await loadJobs();
    } else {
      setSpawnError(res.error || "Failed to spawn swarm jobs");
    }
    setSpawning(false);
  };

  const handleStopJob = async (id: number) => {
    setJobActionId(id);
    setJobsError(null);
    const res = await jarvisApi.stopSwarmJob(id);
    if (!res.ok) {
      setJobsError(res.error || `Failed to stop job #${id}`);
    } else {
      await loadJobs();
    }
    setJobActionId(null);
  };

  const handleDeleteJob = async (id: number) => {
    setJobActionId(id);
    setJobsError(null);
    const res = await jarvisApi.deleteSwarmJob(id);
    if (!res.ok) {
      setJobsError(res.error || `Failed to delete job #${id}`);
    } else {
      await loadJobs();
    }
    setJobActionId(null);
  };

  const handleVisualQa = async () => {
    const targetUrl = qaUrl.trim() || "http://localhost:3000";
    setQaLoading(true);
    setQaError(null);
    setQaOutput(null);

    const res = await jarvisApi.visualQa(targetUrl);
    if (res.ok && res.data) {
      setQaOutput(res.data);
    } else {
      setQaError(res.error || "Visual QA audit failed");
    }
    setQaLoading(false);
  };

  const handleCritic = async () => {
    setCriticLoading(true);
    setCriticError(null);
    setCriticOutput(null);

    const res = await jarvisApi.critic(diffText.trim() || undefined);
    if (res.ok && res.data) {
      setCriticOutput(res.data);
    } else {
      setCriticError(res.error || "Adversarial critic failed");
    }
    setCriticLoading(false);
  };

  const handleCrashDebug = async () => {
    if (!traceText.trim()) {
      setCrashError("Paste a crash stack trace or error log to analyze.");
      return;
    }

    setCrashLoading(true);
    setCrashError(null);
    setCrashOutput(null);

    const res = await jarvisApi.crashDebug(
      traceText.trim(),
      sourceCommand.trim() || "npm run dev"
    );
    if (res.ok && res.data) {
      setCrashOutput(res.data);
    } else {
      setCrashError(res.error || "Crash debugger request failed");
    }
    setCrashLoading(false);
  };

  return (
    <div className="space-y-4">
      {/* Header status strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 px-1">
        <div>
          <h2 className="text-xs font-semibold uppercase tracking-[0.18em] text-zinc-200">
            Engineering Swarm
          </h2>
          <p className="mt-0.5 text-[11px] text-zinc-500">
            Parallel git worktrees, visual QA audits, adversarial diff review &amp; crash triage.
          </p>
        </div>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[10px] font-medium uppercase tracking-wider ${
            connected === false
              ? "border-rose-400/20 bg-rose-400/10 text-rose-300"
              : connected === true
                ? "border-emerald-400/20 bg-emerald-400/10 text-emerald-300"
                : "border-white/10 bg-white/[0.04] text-zinc-400"
          }`}
        >
          <span
            className={`h-1.5 w-1.5 rounded-full ${
              connected === false
                ? "bg-rose-400"
                : connected === true
                  ? "bg-emerald-400"
                  : "bg-zinc-500"
            }`}
          />
          {connected === false
            ? "Offline"
            : connected === true
              ? "Live"
              : "Standby"}
        </span>
      </div>

      {/* Spawn Multi-Agent Worktree Jobs */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
        <div className="mb-3 flex items-center gap-2">
          <GitBranch className="h-3.5 w-3.5 text-zinc-300" />
          <h3 className="text-xs font-medium text-white">
            Spawn Multi-Agent Worktree Jobs
          </h3>
        </div>

        <div className="space-y-2.5">
          <textarea
            value={tasksText}
            onChange={(e) => setTasksText(e.target.value)}
            rows={4}
            placeholder={"One task per line, e.g.\nRefactor auth middleware\nAdd unit tests for parser"}
            className="jarvis-scroll w-full resize-y rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
          />

          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              value={commandTemplate}
              onChange={(e) => setCommandTemplate(e.target.value)}
              placeholder="Optional command template (e.g. codex exec {task})"
              className="flex-1 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <button
              type="button"
              onClick={handleSpawn}
              disabled={spawning}
              className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {spawning ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Play className="h-3.5 w-3.5" />
              )}
              {spawning ? "Spawning..." : "Spawn Swarm"}
            </button>
          </div>

          {spawnError && (
            <p className="text-[11px] text-rose-300">{spawnError}</p>
          )}

          {spawnOutput !== null && (
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {formatJson(spawnOutput)}
            </pre>
          )}
        </div>
      </section>

      {/* Active & Historical Jobs List */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <span className="text-xs font-medium text-white">Swarm Jobs</span>
            <span className="rounded-full border border-white/10 bg-white/[0.04] px-2 py-0.5 font-mono text-[10px] text-zinc-400">
              {jobs.length}
            </span>
          </div>
          <button
            type="button"
            onClick={() => void loadJobs()}
            disabled={jobsLoading}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
          >
            <RefreshCw
              className={`h-3 w-3 ${jobsLoading ? "animate-spin" : ""}`}
            />
            Refresh
          </button>
        </div>

        {jobsError && (
          <p className="mb-2.5 text-[11px] text-rose-300">{jobsError}</p>
        )}

        {jobsLoading && jobs.length === 0 ? (
          <div className="flex items-center gap-2 py-6 text-xs text-zinc-500">
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
            Loading swarm jobs...
          </div>
        ) : jobs.length === 0 ? (
          <div className="rounded-xl border border-dashed border-white/[0.08] bg-black/25 px-3 py-6 text-center text-xs text-zinc-500">
            No swarm jobs queued yet. Spawn worktree tasks above to get started.
          </div>
        ) : (
          <div className="space-y-2">
            {jobs.map((job) => {
              const busy = jobActionId === job.id;
              const isRunning =
                job.status.toLowerCase() === "running" ||
                job.status.toLowerCase() === "active";

              return (
                <div
                  key={job.id}
                  className="flex flex-col gap-2.5 rounded-xl border border-white/[0.07] bg-black/35 p-3 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="min-w-0 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-[10px] text-zinc-500">
                        #{job.id}
                      </span>
                      <span
                        className={`rounded-full border px-2 py-0.5 text-[10px] font-medium uppercase tracking-wider ${statusBadgeClass(job.status)}`}
                      >
                        {job.status}
                      </span>
                      {job.branch && (
                        <span className="truncate rounded-md border border-white/[0.08] bg-white/[0.03] px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                          {job.branch}
                        </span>
                      )}
                      {typeof job.pid === "number" && (
                        <span className="font-mono text-[10px] text-zinc-500">
                          PID {job.pid}
                        </span>
                      )}
                    </div>
                    <p className="truncate text-xs text-zinc-200">
                      {job.task || "Untitled swarm task"}
                    </p>
                    {job.worktree_path && (
                      <p className="truncate font-mono text-[10px] text-zinc-500">
                        {job.worktree_path}
                      </p>
                    )}
                  </div>

                  <div className="flex shrink-0 items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => void handleStopJob(job.id)}
                      disabled={busy || !isRunning}
                      title="Stop job"
                      className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-35"
                    >
                      {busy ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Square className="h-3 w-3" />
                      )}
                      Stop
                    </button>
                    <button
                      type="button"
                      onClick={() => void handleDeleteJob(job.id)}
                      disabled={busy}
                      title="Delete and clean up worktree"
                      className="inline-flex items-center gap-1 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:border-rose-400/30 hover:bg-rose-500/15 hover:text-rose-200 disabled:opacity-35"
                    >
                      <Trash2 className="h-3 w-3" />
                      Cleanup
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>

      {/* Auditors Grid: Visual QA & Adversarial Critic */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* Visual QA URL Auditor */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center gap-2">
            <Eye className="h-3.5 w-3.5 text-zinc-300" />
            <h3 className="text-xs font-medium text-white">
              Visual QA URL Auditor
            </h3>
          </div>

          <div className="space-y-2.5">
            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="url"
                value={qaUrl}
                onChange={(e) => setQaUrl(e.target.value)}
                placeholder="http://localhost:3000"
                className="flex-1 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
              <button
                type="button"
                onClick={() => void handleVisualQa()}
                disabled={qaLoading}
                className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
              >
                {qaLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                {qaLoading ? "Auditing..." : "Run Audit"}
              </button>
            </div>

            {qaError && <p className="text-[11px] text-rose-300">{qaError}</p>}

            {qaOutput !== null && (
              <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                {formatJson(qaOutput)}
              </pre>
            )}
          </div>
        </section>

        {/* Adversarial Critic Diff Auditor */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center gap-2">
            <ShieldAlert className="h-3.5 w-3.5 text-zinc-300" />
            <h3 className="text-xs font-medium text-white">
              Adversarial Critic
            </h3>
          </div>

          <div className="space-y-2.5">
            <textarea
              value={diffText}
              onChange={(e) => setDiffText(e.target.value)}
              rows={3}
              placeholder="Optional git diff to critique (leave blank to audit current working diff)"
              className="jarvis-scroll w-full resize-y rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 font-mono text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />

            <div className="flex justify-end">
              <button
                type="button"
                onClick={() => void handleCritic()}
                disabled={criticLoading}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
              >
                {criticLoading && (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                )}
                {criticLoading ? "Critiquing..." : "Run Critic"}
              </button>
            </div>

            {criticError && (
              <p className="text-[11px] text-rose-300">{criticError}</p>
            )}

            {criticOutput !== null && (
              <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                {formatJson(criticOutput)}
              </pre>
            )}
          </div>
        </section>
      </div>

      {/* Zero-Copy Crash Debugger */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
        <div className="mb-3 flex items-center gap-2">
          <Bug className="h-3.5 w-3.5 text-zinc-300" />
          <h3 className="text-xs font-medium text-white">
            Zero-Copy Crash Debugger
          </h3>
        </div>

        <div className="space-y-2.5">
          <textarea
            value={traceText}
            onChange={(e) => setTraceText(e.target.value)}
            rows={4}
            placeholder="Paste stack trace, exception, or build error output..."
            className="jarvis-scroll w-full resize-y rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 font-mono text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
          />

          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              value={sourceCommand}
              onChange={(e) => setSourceCommand(e.target.value)}
              placeholder="Source command (e.g. npm run dev)"
              className="flex-1 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <button
              type="button"
              onClick={() => void handleCrashDebug()}
              disabled={crashLoading}
              className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {crashLoading && (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              )}
              {crashLoading ? "Diagnosing..." : "Debug Crash"}
            </button>
          </div>

          {crashError && (
            <p className="text-[11px] text-rose-300">{crashError}</p>
          )}

          {crashOutput !== null && (
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {formatJson(crashOutput)}
            </pre>
          )}
        </div>
      </section>
    </div>
  );
}
