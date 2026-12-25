"use client";

import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  Check,
  Copy,
  Loader2,
  MessageSquare,
  Power,
  Radio,
  RefreshCw,
  Send,
  Terminal,
  Trash2,
  VolumeX,
  WifiOff,
} from "lucide-react";
import {
  jarvisApi,
  type BackendJarvisState,
  type HealthResponse,
} from "@/lib/jarvis/backend-client";
import type { JarvisHudEvent } from "@/hooks/use-jarvis-socket";

export interface SystemPanelProps {
  connected: boolean;
  backendState: BackendJarvisState;
  focusMode: boolean;
  events: JarvisHudEvent[];
  onClearEvents: () => void;
  onStateChange?: (s: BackendJarvisState) => void;
}

const OFFLINE_COMMAND = "uvicorn backend.jarvis.main:app --port 8765";
const STATES: readonly BackendJarvisState[] = ["IDLE", "ACTIVE", "WATCHDOG", "MUTED"];
const TIERS = ["master", "vision", "voice", "triage"] as const;
type SwarmTier = (typeof TIERS)[number];

export function SystemPanel({
  connected,
  backendState,
  focusMode,
  events,
  onClearEvents,
  onStateChange,
}: SystemPanelProps) {
  // Offline command copy state
  const [copied, setCopied] = useState(false);

  // Spine health state
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthLoading, setHealthLoading] = useState(false);
  const [healthError, setHealthError] = useState<string | null>(null);

  // State machine control state
  const [stateLoading, setStateLoading] = useState<string | null>(null);
  const [stateError, setStateError] = useState<string | null>(null);
  const [lastStateReason, setLastStateReason] = useState<string | null>(null);

  // Swarm chat tester state
  const [chatMessage, setChatMessage] = useState("");
  const [chatTier, setChatTier] = useState<SwarmTier>("master");
  const [includeMemory, setIncludeMemory] = useState(true);
  const [includeScreen, setIncludeScreen] = useState(false);
  const [chatLoading, setChatLoading] = useState(false);
  const [chatError, setChatError] = useState<string | null>(null);
  const [chatOutput, setChatOutput] = useState<Record<string, unknown> | null>(null);

  // Event feed expanded item
  const [expandedEventId, setExpandedEventId] = useState<string | null>(null);

  const fetchHealth = useCallback(async () => {
    setHealthLoading(true);
    setHealthError(null);
    const res = await jarvisApi.health();
    if (res.ok && res.data) {
      setHealth(res.data);
      if (res.data.state) {
        onStateChange?.(res.data.state);
      }
    } else {
      setHealth(null);
      setHealthError(res.error || "Unable to reach /health endpoint");
    }
    setHealthLoading(false);
  }, [onStateChange]);

  useEffect(() => {
    void fetchHealth();
  }, [fetchHealth]);

  const handleCopyCommand = useCallback(async () => {
    try {
      await navigator.clipboard.writeText(OFFLINE_COMMAND);
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      setCopied(false);
    }
  }, []);

  const handleSetState = useCallback(
    async (target: BackendJarvisState) => {
      setStateLoading(target);
      setStateError(null);
      const res = await jarvisApi.setState(target, "hud");
      if (res.ok && res.data) {
        onStateChange?.(res.data.state);
        setLastStateReason(res.data.last_reason || `transitioned to ${res.data.state}`);
      } else {
        setStateError(res.error || `Failed to set state to ${target}`);
      }
      setStateLoading(null);
    },
    [onStateChange]
  );

  const handleWake = useCallback(async () => {
    setStateLoading("WAKE");
    setStateError(null);
    const res = await jarvisApi.wake();
    if (res.ok && res.data) {
      onStateChange?.(res.data.state);
      setLastStateReason(res.data.last_reason || "hud_wake");
    } else {
      setStateError(res.error || "Failed to wake backend");
    }
    setStateLoading(null);
  }, [onStateChange]);

  const handleMute = useCallback(async () => {
    setStateLoading("HARD_MUTE");
    setStateError(null);
    const res = await jarvisApi.mute();
    if (res.ok && res.data) {
      onStateChange?.(res.data.state);
      setLastStateReason(res.data.last_reason || "hud_hard_mute");
    } else {
      setStateError(res.error || "Failed to mute backend");
    }
    setStateLoading(null);
  }, [onStateChange]);

  const handleChatSubmit = useCallback(
    async (e: React.FormEvent) => {
      e.preventDefault();
      const trimmed = chatMessage.trim();
      if (!trimmed || chatLoading) return;
      setChatLoading(true);
      setChatError(null);
      setChatOutput(null);
      const res = await jarvisApi.chat({
        message: trimmed,
        tier: chatTier,
        include_memory: includeMemory,
        include_screen: includeScreen,
      });
      if (res.ok && res.data) {
        setChatOutput(res.data);
      } else {
        setChatError(res.error || "Chat request failed");
      }
      setChatLoading(false);
    },
    [chatLoading, chatMessage, chatTier, includeMemory, includeScreen]
  );

  return (
    <div className="space-y-4">
      {!connected && (
        <div className="flex flex-col gap-3 rounded-2xl border border-amber-500/25 bg-amber-500/[0.06] p-4 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex items-start gap-3">
            <WifiOff className="mt-0.5 h-4 w-4 shrink-0 text-amber-300" />
            <div className="space-y-1">
              <p className="text-xs font-medium text-amber-200">
                WebSocket offline — FastAPI spine not connected
              </p>
              <code className="block rounded-lg border border-white/[0.08] bg-black/50 px-2.5 py-1 font-mono text-[11px] text-zinc-200">
                {OFFLINE_COMMAND}
              </code>
            </div>
          </div>
          <button
            type="button"
            onClick={() => void handleCopyCommand()}
            className="inline-flex shrink-0 items-center justify-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-emerald-300" /> : <Copy className="h-3.5 w-3.5" />}
            {copied ? "Copied" : "Copy command"}
          </button>
        </div>
      )}

      <div className="grid gap-4 lg:grid-cols-2">
        {/* Spine Health */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-zinc-300" />
              <h3 className="text-xs font-medium tracking-wide text-white uppercase">
                Spine Health
              </h3>
            </div>
            <button
              type="button"
              onClick={() => void fetchHealth()}
              disabled={healthLoading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-35"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${healthLoading ? "animate-spin" : ""}`} />
              Refresh
            </button>
          </div>

          {healthError && (
            <p className="mb-3 rounded-xl border border-red-500/20 bg-red-500/[0.06] px-3 py-2 text-xs text-red-300">
              {healthError}
            </p>
          )}

          {healthLoading && !health ? (
            <div className="flex items-center gap-2 py-4 text-xs text-zinc-400">
              <Loader2 className="h-3.5 w-3.5 animate-spin" />
              Probing spine health…
            </div>
          ) : health ? (
            <div className="space-y-3">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                <StatusTile label="Status" value={health.status} ok={health.status === "ok"} />
                <StatusTile label="DB" value={health.db_ok ? "OK" : "DOWN"} ok={health.db_ok} />
                <StatusTile
                  label="WS Clients"
                  value={String(health.active_ws_connections)}
                  ok={health.active_ws_connections > 0}
                />
                <StatusTile
                  label="Memory"
                  value={health.services.memory_backend || "—"}
                  ok={Boolean(health.services.memory_backend)}
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <ServiceRow label="Voice Pipeline" active={health.services.voice_running} />
                <ServiceRow label="Cameras" active={health.services.cameras_running} />
                <ServiceRow label="Screen Buffer" active={health.services.screen_buffer_running} />
                <ServiceRow label="Focus Mode" active={health.services.focus_mode} />
              </div>
            </div>
          ) : (
            <p className="py-3 text-xs text-zinc-500">
              No health telemetry available yet. Start the FastAPI spine and click Refresh.
            </p>
          )}
        </section>

        {/* State Machine */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Power className="h-4 w-4 text-zinc-300" />
              <h3 className="text-xs font-medium tracking-wide text-white uppercase">
                State Machine
              </h3>
            </div>
            <div className="flex items-center gap-2">
              {focusMode && (
                <span className="rounded-full border border-white/15 bg-white/[0.08] px-2 py-0.5 text-[10px] font-medium text-zinc-200 uppercase">
                  Focus
                </span>
              )}
              <span className="rounded-full border border-white/15 bg-white/[0.06] px-2.5 py-0.5 font-mono text-[10px] text-white">
                {backendState}
              </span>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
            {STATES.map((st) => {
              const isActive = backendState === st;
              const isBusy = stateLoading === st;
              return (
                <button
                  key={st}
                  type="button"
                  onClick={() => void handleSetState(st)}
                  disabled={stateLoading !== null}
                  className={
                    isActive
                      ? "rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
                      : "rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-35"
                  }
                >
                  {isBusy ? (
                    <span className="inline-flex items-center gap-1.5">
                      <Loader2 className="h-3 w-3 animate-spin" />
                      {st}
                    </span>
                  ) : (
                    st
                  )}
                </button>
              );
            })}
          </div>

          <div className="mt-3 flex flex-wrap gap-2 border-t border-white/[0.06] pt-3">
            <button
              type="button"
              onClick={() => void handleWake()}
              disabled={stateLoading !== null}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {stateLoading === "WAKE" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Radio className="h-3.5 w-3.5" />
              )}
              Wake
            </button>
            <button
              type="button"
              onClick={() => void handleMute()}
              disabled={stateLoading !== null}
              className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-35"
            >
              {stateLoading === "HARD_MUTE" ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <VolumeX className="h-3.5 w-3.5" />
              )}
              Hard Mute
            </button>
          </div>

          {lastStateReason && !stateError && (
            <p className="mt-2 text-[11px] text-zinc-500">
              Last transition: <span className="font-mono text-zinc-300">{lastStateReason}</span>
            </p>
          )}
          {stateError && (
            <p className="mt-2 rounded-xl border border-red-500/20 bg-red-500/[0.06] px-3 py-2 text-xs text-red-300">
              {stateError}
            </p>
          )}
        </section>
      </div>

      {/* Direct OpenRouter Swarm Chat Tester */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <MessageSquare className="h-4 w-4 text-zinc-300" />
            <h3 className="text-xs font-medium tracking-wide text-white uppercase">
              OpenRouter Swarm Chat Tester
            </h3>
          </div>
          <div className="flex items-center gap-1.5">
            {TIERS.map((tier) => (
              <button
                key={tier}
                type="button"
                onClick={() => setChatTier(tier)}
                className={
                  chatTier === tier
                    ? "rounded-lg bg-white px-2.5 py-1 text-[11px] font-medium text-black"
                    : "rounded-lg border border-white/[0.08] bg-white/[0.03] px-2.5 py-1 text-[11px] text-zinc-400 hover:bg-white/[0.08] hover:text-white"
                }
              >
                {tier}
              </button>
            ))}
          </div>
        </div>

        <form onSubmit={(e) => void handleChatSubmit(e)} className="space-y-3">
          <div className="flex flex-col gap-2 sm:flex-row">
            <input
              type="text"
              value={chatMessage}
              onChange={(e) => setChatMessage(e.target.value)}
              placeholder={`Send a prompt to the ${chatTier} tier…`}
              className="w-full flex-1 rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
            />
            <button
              type="submit"
              disabled={chatLoading || !chatMessage.trim()}
              className="inline-flex items-center justify-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {chatLoading ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
              Send
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-4 text-xs text-zinc-400">
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={includeMemory}
                onChange={(e) => setIncludeMemory(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-white/20 bg-black/50 accent-white"
              />
              Include memory
            </label>
            <label className="inline-flex cursor-pointer items-center gap-2">
              <input
                type="checkbox"
                checked={includeScreen}
                onChange={(e) => setIncludeScreen(e.target.checked)}
                className="h-3.5 w-3.5 rounded border-white/20 bg-black/50 accent-white"
              />
              Include screen
            </label>
          </div>
        </form>

        {chatError && (
          <p className="mt-3 rounded-xl border border-red-500/20 bg-red-500/[0.06] px-3 py-2 text-xs text-red-300">
            {chatError}
          </p>
        )}

        {chatOutput && (
          <div className="mt-3 space-y-1.5">
            <span className="text-[10px] font-medium tracking-wider text-zinc-500 uppercase">
              Response
            </span>
            <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
              {JSON.stringify(chatOutput, null, 2)}
            </pre>
          </div>
        )}
      </section>

      {/* Live WebSocket Event Feed */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
        <div className="mb-3 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Terminal className="h-4 w-4 text-zinc-300" />
            <h3 className="text-xs font-medium tracking-wide text-white uppercase">
              Live WebSocket Events
            </h3>
            <span className="rounded-full border border-white/[0.08] bg-black/40 px-2 py-0.5 font-mono text-[10px] text-zinc-400">
              {events.length}
            </span>
          </div>
          <button
            type="button"
            onClick={onClearEvents}
            disabled={events.length === 0}
            className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-35"
          >
            <Trash2 className="h-3.5 w-3.5" />
            Clear
          </button>
        </div>

        {events.length === 0 ? (
          <p className="rounded-xl border border-white/[0.06] bg-black/30 px-3 py-6 text-center text-xs text-zinc-500">
            No WebSocket events received yet.
          </p>
        ) : (
          <div className="jarvis-scroll max-h-64 space-y-2 overflow-auto pr-1">
            {events.map((evt) => {
              const isExpanded = expandedEventId === evt.id;
              return (
                <div
                  key={evt.id}
                  className="rounded-xl border border-white/[0.07] bg-black/35 p-2.5"
                >
                  <button
                    type="button"
                    onClick={() => setExpandedEventId(isExpanded ? null : evt.id)}
                    className="flex w-full items-center justify-between gap-2 text-left"
                  >
                    <span className="font-mono text-[11px] font-medium text-white">
                      {evt.type}
                    </span>
                    <span className="shrink-0 font-mono text-[10px] text-zinc-500">
                      {evt.timestamp}
                    </span>
                  </button>
                  {isExpanded && (
                    <pre className="jarvis-scroll mt-2 max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                      {JSON.stringify(evt.payload, null, 2)}
                    </pre>
                  )}
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}

function StatusTile({
  label,
  value,
  ok,
}: {
  label: string;
  value: string;
  ok: boolean;
}) {
  return (
    <div className="rounded-xl border border-white/[0.07] bg-black/35 px-3 py-2">
      <div className="text-[10px] text-zinc-500 uppercase">{label}</div>
      <div className="mt-0.5 flex items-center gap-1.5 font-mono text-xs text-white">
        <span
          className={`h-1.5 w-1.5 shrink-0 rounded-full ${ok ? "bg-emerald-400" : "bg-zinc-600"}`}
        />
        <span className="truncate">{value}</span>
      </div>
    </div>
  );
}

function ServiceRow({ label, active }: { label: string; active: boolean }) {
  return (
    <div className="flex items-center justify-between rounded-xl border border-white/[0.06] bg-black/25 px-3 py-1.5 text-xs">
      <span className="text-zinc-400">{label}</span>
      <span className={`font-mono text-[10px] uppercase ${active ? "text-emerald-300" : "text-zinc-500"}`}>
        {active ? "ON" : "OFF"}
      </span>
    </div>
  );
}
