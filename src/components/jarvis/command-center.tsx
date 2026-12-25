"use client";

import { useState } from "react";
import {
  Activity,
  BarChart3,
  Bot,
  Camera,
  Globe,
  Monitor,
  Plug,
  Rocket,
  ShieldAlert,
  Wifi,
  WifiOff,
  X,
} from "lucide-react";
import type { BackendJarvisState } from "@/lib/jarvis/backend-client";
import type { JarvisHudEvent } from "@/hooks/use-jarvis-socket";
import { SystemPanel } from "./panels/system-panel";
import { PerceptionPanel } from "./panels/perception-panel";
import { BrowserPanel } from "./panels/browser-panel";
import { OSControlPanel } from "./panels/os-control-panel";
import { ConnectorsPanel } from "./panels/connectors-panel";
import { AnalyticsPanel } from "./panels/analytics-panel";
import { SwarmPanel } from "./panels/swarm-panel";
import { MoonshotsPanel } from "./panels/moonshots-panel";

type TabId =
  | "system"
  | "perception"
  | "browser"
  | "os"
  | "connectors"
  | "analytics"
  | "swarm"
  | "moonshots";

const TABS: {
  id: TabId;
  label: string;
  subtitle: string;
  icon: typeof Activity;
}[] = [
  { id: "system", label: "Spine", subtitle: "FastAPI · WS · LLM", icon: Activity },
  { id: "perception", label: "Perception", subtitle: "Cameras · Lens · Screen", icon: Camera },
  { id: "browser", label: "Browser", subtitle: "Chrome CDP · Open Loops", icon: Globe },
  { id: "os", label: "Windows OS", subtitle: "Apps · Windows · Voice", icon: Monitor },
  { id: "connectors", label: "Connectors", subtitle: "Weather · News · Markets", icon: Plug },
  { id: "analytics", label: "Analytics", subtitle: "Metrics · Memory", icon: BarChart3 },
  { id: "swarm", label: "Swarm", subtitle: "Worktrees · QA · Critic", icon: Bot },
  { id: "moonshots", label: "Moonshots", subtitle: "8 Next-Gen Modules", icon: Rocket },
];

export interface CommandCenterProps {
  open: boolean;
  onClose: () => void;
  connected: boolean;
  backendState: BackendJarvisState;
  focusMode: boolean;
  events: JarvisHudEvent[];
  onClearEvents: () => void;
  onMute: () => void;
  onWake: () => void;
}

export function CommandCenter({
  open,
  onClose,
  connected,
  backendState,
  focusMode,
  events,
  onClearEvents,
  onMute,
  onWake,
}: CommandCenterProps) {
  const [activeTab, setActiveTab] = useState<TabId>("system");

  if (!open) return null;

  const currentTab = TABS.find((t) => t.id === activeTab) ?? TABS[0];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="JARVIS Command Center"
      className="fixed inset-0 z-40 flex items-center justify-center bg-black/65 p-3 backdrop-blur-md sm:p-6"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="flex h-[min(90dvh,860px)] w-full max-w-6xl flex-col overflow-hidden rounded-3xl border border-white/[0.11] bg-zinc-950/92 shadow-[0_32px_90px_rgba(0,0,0,0.85),inset_0_1px_0_rgba(255,255,255,0.08)] backdrop-blur-2xl sm:flex-row">
        {/* Sidebar Navigation */}
        <aside className="flex shrink-0 flex-row gap-1 overflow-x-auto border-b border-white/[0.08] bg-black/35 p-2 sm:w-56 sm:flex-col sm:gap-0.5 sm:overflow-x-visible sm:overflow-y-auto sm:border-r sm:border-b-0 sm:p-3">
          <div className="mb-1 hidden items-center justify-between px-2 pb-2 pt-0.5 sm:flex">
            <div>
              <p className="font-mono text-[11px] font-medium tracking-[0.22em] text-white">
                COMMAND
              </p>
              <p className="text-[10px] text-zinc-500">All backend systems</p>
            </div>
            <span
              className={`flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider ${
                connected
                  ? "border-emerald-400/25 bg-emerald-400/10 text-emerald-300"
                  : "border-white/10 bg-white/[0.04] text-zinc-500"
              }`}
            >
              {connected ? (
                <Wifi className="h-2.5 w-2.5" />
              ) : (
                <WifiOff className="h-2.5 w-2.5" />
              )}
              {connected ? "Live" : "Offline"}
            </span>
          </div>

          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = tab.id === activeTab;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`flex shrink-0 items-center gap-2.5 rounded-xl px-2.5 py-1.5 text-left transition-all ${
                  active
                    ? "border border-white/15 bg-white/[0.11] text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.12)]"
                    : "border border-transparent text-zinc-400 hover:bg-white/[0.04] hover:text-white"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0 opacity-85" />
                <div className="min-w-0">
                  <p className="truncate text-xs font-medium">{tab.label}</p>
                  <p className="hidden truncate text-[10px] text-zinc-500 sm:block">
                    {tab.subtitle}
                  </p>
                </div>
              </button>
            );
          })}

          <div className="mt-auto hidden space-y-2 border-t border-white/[0.07] pt-3 sm:block">
            <button
              type="button"
              onClick={backendState === "MUTED" ? onWake : onMute}
              className={`flex w-full items-center justify-center gap-2 rounded-xl border px-3 py-2 text-xs font-medium transition-colors ${
                backendState === "MUTED"
                  ? "border-emerald-400/25 bg-emerald-400/10 text-emerald-200 hover:bg-emerald-400/20"
                  : "border-rose-400/20 bg-rose-500/10 text-rose-200 hover:bg-rose-500/20"
              }`}
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              <span>{backendState === "MUTED" ? "Wake Daemon" : "Hard Mute"}</span>
            </button>
            <p className="text-center font-mono text-[9px] tracking-wider text-zinc-600">
              CTRL+K · CTRL+SHIFT+M
            </p>
          </div>
        </aside>

        {/* Main Content Pane */}
        <section className="flex min-w-0 flex-1 flex-col overflow-hidden">
          <header className="flex shrink-0 items-center justify-between border-b border-white/[0.08] px-5 py-3.5">
            <div>
              <h2 className="text-sm font-medium text-white">{currentTab.label}</h2>
              <p className="text-[11px] text-zinc-500">{currentTab.subtitle}</p>
            </div>
            <div className="flex items-center gap-2">
              <span className="rounded-full border border-white/[0.09] bg-white/[0.04] px-2.5 py-1 font-mono text-[10px] uppercase tracking-wider text-zinc-300">
                {backendState}
              </span>
              <button
                type="button"
                onClick={onClose}
                aria-label="Close Command Center"
                className="flex h-8 w-8 items-center justify-center rounded-full border border-white/[0.08] text-zinc-400 transition-colors hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </header>

          <div className="jarvis-scroll flex-1 overflow-y-auto p-4 sm:p-5">
            {activeTab === "system" && (
              <SystemPanel
                connected={connected}
                backendState={backendState}
                focusMode={focusMode}
                events={events}
                onClearEvents={onClearEvents}
              />
            )}
            {activeTab === "perception" && (
              <PerceptionPanel connected={connected} />
            )}
            {activeTab === "browser" && <BrowserPanel connected={connected} />}
            {activeTab === "os" && <OSControlPanel connected={connected} />}
            {activeTab === "connectors" && (
              <ConnectorsPanel connected={connected} />
            )}
            {activeTab === "analytics" && (
              <AnalyticsPanel connected={connected} />
            )}
            {activeTab === "swarm" && <SwarmPanel connected={connected} />}
            {activeTab === "moonshots" && (
              <MoonshotsPanel connected={connected} />
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
