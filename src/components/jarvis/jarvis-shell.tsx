"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Blocks,
  ExternalLink,
  Globe,
  MessageSquareText,
  Mic,
  MicOff,
  Sparkles,
  Square,
  Trash2,
  Volume2,
  VolumeX,
  X,
} from "lucide-react";
import {
  PARTICLE_AGENT_STATES,
  ParticleAgent,
  type ParticleAgentState,
} from "@/components/ui/particle-agent";
import {
  JARVIS_SKILLS,
  PLANNED_EXTENSION_SLOTS,
} from "@/lib/jarvis/skills";
import {
  createSpeechRecognition,
  isSpeechRecognitionSupported,
  speakText,
  startMicLevelMonitor,
  stopSpeaking,
  type SpeechRecognitionLike,
} from "@/lib/jarvis/speech";
import type { JarvisMessage, SearchResult } from "@/lib/jarvis/types";

const QUICK_PROMPTS = [
  "What time is it?",
  "Search for James Webb telescope",
  "Who invented Python?",
  "Switch to thinking mode",
];

function createId() {
  return `${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function formatTime() {
  return new Date().toLocaleTimeString([], {
    hour: "numeric",
    minute: "2-digit",
  });
}

export function JarvisShell() {
  const [state, setState] = useState<ParticleAgentState>("idle");
  const [audioLevel, setAudioLevel] = useState(0);
  const [input, setInput] = useState("");
  const [interimText, setInterimText] = useState("");
  const [isListening, setIsListening] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [messages, setMessages] = useState<JarvisMessage[]>([]);
  const [liveStatus, setLiveStatus] = useState<string>("");
  const [drawerOpen, setDrawerOpen] = useState<"transcript" | "modules" | null>(
    null
  );
  const [showStateBar, setShowStateBar] = useState(false);
  const [providerBadge, setProviderBadge] = useState<string>("ready");

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const stopMicMonitorRef = useRef<(() => void) | null>(null);
  const stopSpeakRef = useRef<(() => void) | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const speechSupported =
    typeof window !== "undefined" ? isSpeechRecognitionSupported() : true;

  // Keep latest transcript scrolled into view when drawer is open
  useEffect(() => {
    if (drawerOpen === "transcript") {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, drawerOpen]);

  // Clean up audio/speech listeners on unmount
  useEffect(() => {
    return () => {
      recognitionRef.current?.stop();
      stopMicMonitorRef.current?.();
      stopSpeakRef.current?.();
      stopSpeaking();
    };
  }, []);

  const searchWeb = useCallback(async (query: string): Promise<SearchResult[]> => {
    try {
      const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`);
      if (!res.ok) return [];
      const data = await res.json();
      return Array.isArray(data.results) ? data.results : [];
    } catch {
      return [];
    }
  }, []);

  const clearMessages = useCallback(() => {
    setMessages([]);
    setLiveStatus("");
  }, []);

  const deliverReply = useCallback(
    (
      text: string,
      opts?: {
        sources?: SearchResult[];
        skillId?: string;
        endState?: ParticleAgentState;
      }
    ) => {
      const assistantMsg: JarvisMessage = {
        id: createId(),
        role: "assistant",
        content: text,
        timestamp: formatTime(),
        stateUsed: opts?.endState ?? "speaking",
        sources: opts?.sources,
        skillId: opts?.skillId,
      };
      setMessages((prev) => [...prev, assistantMsg]);
      setLiveStatus(text);

      if (!voiceEnabled) {
        setState(opts?.endState ?? "idle");
        return;
      }

      stopSpeakRef.current?.();
      setIsSpeaking(true);
      setState("speaking");

      stopSpeakRef.current = speakText({
        text,
        onStart: () => {
          setIsSpeaking(true);
          setState("speaking");
        },
        onLevel: (lvl) => setAudioLevel(lvl),
        onEnd: () => {
          setIsSpeaking(false);
          setAudioLevel(0);
          setState((current) =>
            current === "speaking" ? opts?.endState ?? "idle" : current
          );
        },
      });
    },
    [voiceEnabled]
  );

  const handleSubmit = useCallback(
    async (rawText: string) => {
      const text = rawText.trim();
      if (!text || isBusy) return;

      // Stop any ongoing speech/listening first
      if (isListening) {
        recognitionRef.current?.stop();
        stopMicMonitorRef.current?.();
        setIsListening(false);
      }
      stopSpeakRef.current?.();
      stopSpeaking();
      setIsSpeaking(false);
      setInput("");
      setInterimText("");
      setIsBusy(true);

      const userMsg: JarvisMessage = {
        id: createId(),
        role: "user",
        content: text,
        timestamp: formatTime(),
      };
      setMessages((prev) => [...prev, userMsg]);

      try {
        // 1. Run matching extensible skills
        let collectedSources: SearchResult[] = [];
        for (const skill of JARVIS_SKILLS) {
          if (!skill.enabled || !skill.match(text)) continue;

          if (skill.id === "web_search") {
            setLiveStatus("Searching the web...");
            setState("research");
          } else {
            setState("thinking");
          }

          const result = await skill.execute(text, {
            setState,
            clearMessages,
            searchWeb,
          });

          if (result.sources?.length) {
            collectedSources = result.sources;
          }

          if (result.handled && result.reply) {
            if (skill.id === "clear") {
              setMessages([
                {
                  id: createId(),
                  role: "assistant",
                  content: result.reply,
                  timestamp: formatTime(),
                  skillId: skill.id,
                },
              ]);
              setState("idle");
              setLiveStatus(result.reply);
            } else {
              deliverReply(result.reply, {
                sources: result.sources,
                skillId: skill.id,
                endState:
                  skill.id === "state_control" ? result.state ?? "idle" : "idle",
              });
            }
            setIsBusy(false);
            return;
          }
        }

        // 2. Ask /api/chat (LLM if configured, otherwise smart local synthesizer + web search)
        setState(collectedSources.length ? "analyse" : "thinking");
        setLiveStatus(
          collectedSources.length
            ? `Reviewing ${collectedSources.length} sources...`
            : "Thinking..."
        );

        const history = messages.slice(-6).map((m) => ({
          role: m.role === "assistant" ? ("assistant" as const) : ("user" as const),
          content: m.content,
        }));

        const res = await fetch("/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: text,
            sources: collectedSources,
            history,
          }),
        });

        if (!res.ok) {
          throw new Error("Chat request failed");
        }

        const data = await res.json();
        if (data.provider) setProviderBadge(data.provider);

        deliverReply(
          data.reply || "I processed that, though I have nothing extra to add.",
          {
            sources: collectedSources,
            endState: "idle",
          }
        );
      } catch {
        setState("error");
        const errText =
          "I ran into an issue reaching my core service. Please try again.";
        setLiveStatus(errText);
        setMessages((prev) => [
          ...prev,
          {
            id: createId(),
            role: "assistant",
            content: errText,
            timestamp: formatTime(),
            stateUsed: "error",
          },
        ]);
      } finally {
        setIsBusy(false);
      }
    },
    [isBusy, isListening, messages, clearMessages, searchWeb, deliverReply]
  );

  const stopListening = useCallback(() => {
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    stopMicMonitorRef.current?.();
    stopMicMonitorRef.current = null;
    setIsListening(false);
    setAudioLevel(0);
    setInterimText("");
    setState((curr) =>
      curr === "listening" || curr === "voice" ? "idle" : curr
    );
  }, []);

  const toggleListening = useCallback(async () => {
    if (isListening) {
      stopListening();
      return;
    }

    if (!isSpeechRecognitionSupported()) {
      setLiveStatus(
        "Voice recognition isn't supported in this browser. Try Chrome or Edge, or type below."
      );
      setState("error");
      setTimeout(() => setState("idle"), 2400);
      return;
    }

    // Stop speaking if user interrupts JARVIS
    stopSpeakRef.current?.();
    stopSpeaking();
    setIsSpeaking(false);

    const recognition = createSpeechRecognition();
    if (!recognition) return;

    recognitionRef.current = recognition;
    setIsListening(true);
    setState("voice");
    setLiveStatus("Listening...");
    setInterimText("");

    let finalTranscript = "";

    recognition.onresult = (event) => {
      let interim = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        const transcript = result[0]?.transcript || "";
        if (result.isFinal) {
          finalTranscript += transcript;
        } else {
          interim += transcript;
        }
      }
      setInterimText((finalTranscript + interim).trim());
    };

    recognition.onerror = (event) => {
      if (event.error !== "no-speech" && event.error !== "aborted") {
        setLiveStatus(`Mic issue: ${event.error}. You can also type below.`);
        setState("error");
      }
    };

    recognition.onend = () => {
      stopMicMonitorRef.current?.();
      stopMicMonitorRef.current = null;
      setIsListening(false);
      setAudioLevel(0);

      const captured = finalTranscript.trim();
      setInterimText("");
      if (captured) {
        void handleSubmit(captured);
      } else {
        setState((curr) =>
      curr === "listening" || curr === "voice" ? "idle" : curr
    );
      }
    };

    // Start live mic audio meter for particle reactivity
    stopMicMonitorRef.current = await startMicLevelMonitor((lvl) => {
      setAudioLevel(lvl);
    });

    try {
      recognition.start();
    } catch {
      stopListening();
    }
  }, [isListening, stopListening, handleSubmit]);

  // Global Spacebar shortcut to push-to-talk (when not typing in an input)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable);
      if (typing) return;

      if (e.code === "Space" && !e.repeat) {
        e.preventDefault();
        void toggleListening();
      } else if (e.key === "Escape") {
        if (drawerOpen) setDrawerOpen(null);
        else if (isListening) stopListening();
        else if (isSpeaking) {
          stopSpeakRef.current?.();
          stopSpeaking();
          setIsSpeaking(false);
          setState("idle");
        }
      }
    };

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toggleListening, drawerOpen, isListening, isSpeaking, stopListening]);

  const activeStateInfo =
    PARTICLE_AGENT_STATES.find((s) => s.id === state) ??
    PARTICLE_AGENT_STATES[0];

  const latestSources =
    [...messages].reverse().find((m) => m.sources && m.sources.length > 0)
      ?.sources ?? [];

  return (
    <main className="relative flex h-[100dvh] w-screen flex-col overflow-hidden bg-black text-zinc-100">
      {/* Full-screen WebGL Particle Agent mascot */}
      <ParticleAgent
        state={state}
        level={state === "voice" && isListening ? audioLevel : undefined}
        className="fixed inset-0 z-0 h-[100dvh] w-screen"
      />

      {/* Top minimal HUD */}
      <header className="pointer-events-none relative z-20 flex items-center justify-between px-5 py-4 sm:px-8 sm:py-5">
        <div className="pointer-events-auto flex items-center gap-3">
          <div className="flex items-center gap-2 rounded-full border border-white/10 bg-white/[0.04] px-3.5 py-1.5 backdrop-blur-md">
            <span
              className={`h-1.5 w-1.5 rounded-full transition-colors ${
                state === "error"
                  ? "bg-rose-400 shadow-[0_0_8px_rgba(251,113,133,0.9)]"
                  : state === "asleep"
                    ? "bg-zinc-600"
                    : state === "listening" || state === "speaking" || state === "research"
                      ? "bg-white shadow-[0_0_10px_rgba(255,255,255,0.95)]"
                      : "bg-zinc-300"
              }`}
            />
            <span className="font-mono text-xs font-medium tracking-[0.22em] text-white">
              JARVIS
            </span>
          </div>

          <button
            type="button"
            onClick={() => setShowStateBar((v) => !v)}
            title="Toggle particle state controls"
            className="hidden items-center gap-1.5 rounded-full border border-white/10 bg-white/[0.03] px-3 py-1.5 text-xs text-zinc-400 backdrop-blur-md transition-colors hover:border-white/20 hover:text-white sm:flex"
          >
            <Sparkles className="h-3.5 w-3.5" />
            <span>{activeStateInfo.label}</span>
          </button>
        </div>

        <nav className="pointer-events-auto flex items-center gap-2">
          <button
            type="button"
            onClick={() => {
              if (voiceEnabled) {
                stopSpeakRef.current?.();
                stopSpeaking();
                setIsSpeaking(false);
              }
              setVoiceEnabled((v) => !v);
            }}
            aria-label={voiceEnabled ? "Mute voice output" : "Unmute voice output"}
            title={voiceEnabled ? "Voice output on" : "Voice output muted"}
            className={`flex h-9 w-9 items-center justify-center rounded-full border backdrop-blur-md transition-colors ${
              voiceEnabled
                ? "border-white/12 bg-white/[0.05] text-white hover:bg-white/10"
                : "border-white/8 bg-white/[0.02] text-zinc-500 hover:text-zinc-300"
            }`}
          >
            {voiceEnabled ? (
              <Volume2 className="h-4 w-4" />
            ) : (
              <VolumeX className="h-4 w-4" />
            )}
          </button>

          <button
            type="button"
            onClick={() =>
              setDrawerOpen((d) => (d === "transcript" ? null : "transcript"))
            }
            className={`flex h-9 items-center gap-2 rounded-full border px-3.5 text-xs backdrop-blur-md transition-colors ${
              drawerOpen === "transcript"
                ? "border-white/25 bg-white/15 text-white"
                : "border-white/10 bg-white/[0.04] text-zinc-300 hover:border-white/20 hover:text-white"
            }`}
          >
            <MessageSquareText className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Transcript</span>
            {messages.length > 0 && (
              <span className="rounded-full bg-white/15 px-1.5 py-0.5 font-mono text-[10px] text-white">
                {messages.length}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() =>
              setDrawerOpen((d) => (d === "modules" ? null : "modules"))
            }
            className={`flex h-9 items-center gap-2 rounded-full border px-3.5 text-xs backdrop-blur-md transition-colors ${
              drawerOpen === "modules"
                ? "border-white/25 bg-white/15 text-white"
                : "border-white/10 bg-white/[0.04] text-zinc-300 hover:border-white/20 hover:text-white"
            }`}
          >
            <Blocks className="h-3.5 w-3.5" />
            <span className="hidden sm:inline">Modules</span>
          </button>
        </nav>
      </header>

      {/* Center Spacer + Live Caption */}
      <div className="pointer-events-none relative z-10 flex flex-1 flex-col items-center justify-end px-5 pb-6 text-center">
        {(interimText || (liveStatus && drawerOpen !== "transcript")) && (
          <div
            className={`pointer-events-auto mb-3 max-w-xl rounded-2xl border border-white/10 bg-black/45 px-4 py-2.5 backdrop-blur-md transition-all ${
              drawerOpen === "modules" ? "lg:mr-80" : ""
            }`}
          >
            {interimText ? (
              <p className="text-sm text-white/95">&ldquo;{interimText}&rdquo;</p>
            ) : (
              <p className="line-clamp-3 text-sm leading-relaxed text-zinc-200/95">
                {liveStatus}
              </p>
            )}
            {!interimText && latestSources.length > 0 && (
              <button
                type="button"
                onClick={() => setDrawerOpen("transcript")}
                className="mt-1.5 inline-flex items-center gap-1.5 text-[11px] text-zinc-400 transition-colors hover:text-white"
              >
                <Globe className="h-3 w-3" />
                <span>
                  {latestSources.length} web source
                  {latestSources.length > 1 ? "s" : ""} attached
                </span>
              </button>
            )}
          </div>
        )}
      </div>

      {/* Bottom Floating Command Dock */}
      <footer className="pointer-events-none relative z-20 flex flex-col items-center gap-3 px-4 pb-6 sm:pb-8">
        {/* Optional 12-state radio bar matching the 21st.dev Particle Agent demo */}
        {showStateBar && (
          <div
            role="radiogroup"
            aria-label="Agent state"
            className="pointer-events-auto flex max-w-full flex-wrap justify-center gap-1 rounded-2xl border border-white/10 bg-white/[0.05] p-1.5 backdrop-blur-md"
          >
            {PARTICLE_AGENT_STATES.map((item) => (
              <button
                key={item.id}
                id={`state-${item.id}`}
                type="button"
                role="radio"
                aria-checked={state === item.id}
                title={item.note}
                onClick={() => setState(item.id)}
                className={`rounded-xl px-3 py-1.5 text-xs transition-colors ${
                  state === item.id
                    ? "bg-white/15 text-white shadow-[inset_0_1px_0_rgb(255_255_255/0.2)]"
                    : "text-white/55 hover:text-white"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        )}

        {/* Quick suggestions when conversation is fresh */}
        {messages.length === 0 && !showStateBar && (
          <div className="pointer-events-auto flex max-w-2xl flex-wrap justify-center gap-1.5">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                onClick={() => void handleSubmit(prompt)}
                className="rounded-full border border-white/10 bg-white/[0.03] px-3 py-1 text-[11px] text-zinc-400 backdrop-blur-md transition-colors hover:border-white/25 hover:bg-white/[0.08] hover:text-white"
              >
                {prompt}
              </button>
            ))}
          </div>
        )}

        {/* Main Input + Mic Bar */}
        <form
          onSubmit={(e) => {
            e.preventDefault();
            void handleSubmit(input);
          }}
          className="pointer-events-auto flex w-full max-w-2xl items-center gap-2 rounded-full border border-white/12 bg-white/[0.055] p-1.5 shadow-[0_12px_40px_rgba(0,0,0,0.65)] backdrop-blur-xl"
        >
          {/* Voice / Mic trigger */}
          <div className="relative flex shrink-0 items-center justify-center">
            {isListening && (
              <span
                aria-hidden="true"
                className="animate-jarvis-ring pointer-events-none absolute inset-0 rounded-full border border-white/70"
              />
            )}
            <button
              type="button"
              onClick={() => void toggleListening()}
              aria-label={isListening ? "Stop listening" : "Start listening"}
              title={
                speechSupported
                  ? "Click or press Space to talk"
                  : "Voice recognition unavailable in this browser"
              }
              className={`relative flex h-10 w-10 items-center justify-center rounded-full transition-all ${
                isListening
                  ? "bg-white text-black shadow-[0_0_24px_rgba(255,255,255,0.55)]"
                  : "bg-white/10 text-white hover:bg-white/20"
              }`}
            >
              {isListening ? (
                <MicOff className="h-4 w-4" />
              ) : (
                <Mic className="h-4 w-4" />
              )}
            </button>
          </div>

          <input
            ref={inputRef}
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder={
              isListening
                ? "Listening..."
                : "Ask JARVIS, search the web, or press Space to speak"
            }
            className="min-w-0 flex-1 bg-transparent px-2 text-sm text-white placeholder-zinc-500 outline-none"
          />

          {isSpeaking ? (
            <button
              type="button"
              onClick={() => {
                stopSpeakRef.current?.();
                stopSpeaking();
                setIsSpeaking(false);
                setAudioLevel(0);
                setState("idle");
              }}
              aria-label="Stop speaking"
              title="Stop speaking"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white/15 text-white transition-colors hover:bg-white/25"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim() || isBusy}
              aria-label="Send message"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white text-black transition-opacity hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-30"
            >
              <ArrowUp className="h-4 w-4" />
            </button>
          )}
        </form>

        <p className="font-mono text-[10px] tracking-wider text-zinc-600">
          SPACE TO TALK · ESC TO STOP · ENGINE: {providerBadge.toUpperCase()}
        </p>
      </footer>

      {/* Slide-over Drawer: Transcript / Search Sources OR Extensible Modules */}
      {drawerOpen && (
        <aside className="fixed right-4 top-20 bottom-28 z-30 flex w-[calc(100vw-2rem)] max-w-sm flex-col overflow-hidden rounded-3xl border border-white/12 bg-zinc-950/85 shadow-2xl backdrop-blur-2xl sm:right-6">
          <div className="flex items-center justify-between border-b border-white/10 px-5 py-3.5">
            <div>
              <h2 className="text-sm font-medium text-white">
                {drawerOpen === "transcript"
                  ? "Transcript & Sources"
                  : "Modules & States"}
              </h2>
              <p className="text-[11px] text-zinc-500">
                {drawerOpen === "transcript"
                  ? "Live conversation and web search results"
                  : "Installed skills & mascot state controls"}
              </p>
            </div>
            <div className="flex items-center gap-1">
              {drawerOpen === "transcript" && messages.length > 0 && (
                <button
                  type="button"
                  onClick={clearMessages}
                  aria-label="Clear transcript"
                  title="Clear transcript"
                  className="flex h-8 w-8 items-center justify-center rounded-full text-zinc-400 transition-colors hover:bg-white/10 hover:text-white"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
              <button
                type="button"
                onClick={() => setDrawerOpen(null)}
                aria-label="Close panel"
                className="flex h-8 w-8 items-center justify-center rounded-full text-zinc-400 transition-colors hover:bg-white/10 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="jarvis-scroll flex-1 overflow-y-auto px-4 py-4">
            {drawerOpen === "transcript" ? (
              messages.length === 0 ? (
                <div className="flex h-full flex-col items-center justify-center gap-2 text-center text-zinc-500">
                  <Sparkles className="h-5 w-5 opacity-60" />
                  <p className="text-xs">
                    Nothing here yet. Speak or type to start talking with JARVIS.
                  </p>
                </div>
              ) : (
                <div className="space-y-4">
                  {messages.map((msg) => (
                    <div
                      key={msg.id}
                      className={`flex flex-col gap-1.5 ${
                        msg.role === "user" ? "items-end" : "items-start"
                      }`}
                    >
                      <div
                        className={`max-w-[90%] rounded-2xl px-3.5 py-2.5 text-xs leading-relaxed ${
                          msg.role === "user"
                            ? "bg-white text-black"
                            : "border border-white/10 bg-white/[0.05] text-zinc-100"
                        }`}
                      >
                        {msg.content}
                      </div>

                      {msg.sources && msg.sources.length > 0 && (
                        <div className="w-full space-y-1.5 pt-1">
                          {msg.sources.map((src, idx) => (
                            <a
                              key={`${src.url}-${idx}`}
                              href={src.url}
                              target="_blank"
                              rel="noreferrer"
                              className="group block rounded-xl border border-white/8 bg-white/[0.03] px-3 py-2 transition-colors hover:border-white/20 hover:bg-white/[0.07]"
                            >
                              <div className="flex items-start justify-between gap-2">
                                <span className="line-clamp-1 text-[11px] font-medium text-zinc-200 group-hover:text-white">
                                  {src.title}
                                </span>
                                <ExternalLink className="mt-0.5 h-3 w-3 shrink-0 text-zinc-500 group-hover:text-white" />
                              </div>
                              <p className="mt-0.5 line-clamp-2 text-[10px] text-zinc-500">
                                {src.snippet}
                              </p>
                              <span className="mt-1 inline-block font-mono text-[9px] uppercase tracking-wider text-zinc-600">
                                {src.source}
                              </span>
                            </a>
                          ))}
                        </div>
                      )}

                      <span className="px-1 font-mono text-[10px] text-zinc-600">
                        {msg.role === "user" ? "YOU" : "JARVIS"} · {msg.timestamp}
                      </span>
                    </div>
                  ))}
                  <div ref={messagesEndRef} />
                </div>
              )
            ) : (
              <div className="space-y-6">
                {/* Particle States */}
                <section>
                  <div className="mb-2 flex items-center justify-between">
                    <h3 className="font-mono text-[10px] uppercase tracking-[0.18em] text-zinc-500">
                      Mascot States
                    </h3>
                    <button
                      type="button"
                      onClick={() => setShowStateBar((v) => !v)}
                      className="text-[11px] text-zinc-400 transition-colors hover:text-white"
                    >
                      {showStateBar ? "Hide dock bar" : "Pin to dock"}
                    </button>
                  </div>
                  <div className="grid grid-cols-3 gap-1.5">
                    {PARTICLE_AGENT_STATES.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        title={item.note}
                        onClick={() => setState(item.id)}
                        className={`rounded-xl border px-2 py-2 text-[11px] transition-colors ${
                          state === item.id
                            ? "border-white/30 bg-white/15 text-white"
                            : "border-white/8 bg-white/[0.03] text-zinc-400 hover:border-white/20 hover:text-white"
                        }`}
                      >
                        {item.label}
                      </button>
                    ))}
                  </div>
                </section>

                {/* Active Skills */}
                <section>
                  <h3 className="mb-2 font-mono text-[10px] uppercase tracking-[0.18em] text-zinc-500">
                    Active Skills
                  </h3>
                  <div className="space-y-2">
                    {JARVIS_SKILLS.map((skill) => (
                      <div
                        key={skill.id}
                        className="rounded-2xl border border-white/10 bg-white/[0.03] p-3"
                      >
                        <div className="flex items-center justify-between">
                          <span className="text-xs font-medium text-white">
                            {skill.name}
                          </span>
                          <span className="rounded-full bg-white/10 px-2 py-0.5 font-mono text-[9px] uppercase tracking-wider text-zinc-300">
                            Active
                          </span>
                        </div>
                        <p className="mt-1 text-[11px] leading-relaxed text-zinc-500">
                          {skill.description}
                        </p>
                      </div>
                    ))}
                  </div>
                </section>

                {/* Future Feature Slots */}
                <section>
                  <h3 className="mb-2 font-mono text-[10px] uppercase tracking-[0.18em] text-zinc-500">
                    Extension Slots
                  </h3>
                  <div className="grid grid-cols-2 gap-2">
                    {PLANNED_EXTENSION_SLOTS.map((slot) => (
                      <div
                        key={slot.id}
                        className="rounded-2xl border border-dashed border-white/12 bg-white/[0.015] p-3"
                      >
                        <p className="text-xs font-medium text-zinc-300">
                          {slot.name}
                        </p>
                        <p className="mt-0.5 font-mono text-[9px] uppercase tracking-wider text-zinc-600">
                          {slot.status}
                        </p>
                      </div>
                    ))}
                  </div>
                </section>
              </div>
            )}
          </div>
        </aside>
      )}
    </main>
  );
}
