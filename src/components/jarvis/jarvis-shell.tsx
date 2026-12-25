"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowUp,
  Blocks,
  ExternalLink,
  LayoutGrid,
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
  playPcm24kBase64,
  speakText,
  startMicLevelMonitor,
  stopSpeaking,
  warmUpVoices,
  type SpeechRecognitionLike,
} from "@/lib/jarvis/speech";
import { CommandCenter } from "@/components/jarvis/command-center";
import { useJarvisSocket } from "@/hooks/use-jarvis-socket";
import { JARVIS_BACKEND_URL, jarvisApi } from "@/lib/jarvis/backend-client";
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
  const [input, setInput] = useState("");
  const [interimText, setInterimText] = useState("");
  const [isListening, setIsListening] = useState(false);
  const [isBusy, setIsBusy] = useState(false);
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [isSpeaking, setIsSpeaking] = useState(false);
  const [messages, setMessages] = useState<JarvisMessage[]>([]);
  const [drawerOpen, setDrawerOpen] = useState<"transcript" | "modules" | null>(
    null
  );
  const [showStateBar, setShowStateBar] = useState(false);
  const [commandOpen, setCommandOpen] = useState(false);
  const [providerBadge, setProviderBadge] = useState<string>("ready");

  const {
    connected: backendConnected,
    backendState,
    focusMode,
    gazeTarget,
    events: backendEvents,
    sendMute,
    sendWake,
    clearEvents: clearBackendEvents,
  } = useJarvisSocket();

  // Audio level stored in a ref to avoid 60fps React re-renders while listening/speaking
  const audioLevelRef = useRef(0);
  const micHaloRef = useRef<HTMLSpanElement | null>(null);
  const messagesRef = useRef<JarvisMessage[]>([]);
  const abortControllerRef = useRef<AbortController | null>(null);

  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const stopMicMonitorRef = useRef<(() => void) | null>(null);
  const stopSpeakRef = useRef<(() => void) | null>(null);
  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const micSessionRef = useRef(0);

  const updateAudioLevel = useCallback((lvl: number) => {
    audioLevelRef.current = lvl;
    const halo = micHaloRef.current;
    if (halo) {
      halo.style.transform = `scale(${1 + lvl * 0.55})`;
      halo.style.opacity = `${0.16 + lvl * 0.35}`;
    }
  }, []);

  useEffect(() => {
    messagesRef.current = messages;
  }, [messages]);

  // Pre-warm voices and API route so first prompt & voice reply are instantaneous
  useEffect(() => {
    warmUpVoices();
    fetch("/api/chat", { method: "GET" }).catch(() => {});
  }, []);

  const speechSupported =
    typeof window !== "undefined" ? isSpeechRecognitionSupported() : true;

  // Keep latest transcript scrolled into view when drawer is open
  useEffect(() => {
    if (drawerOpen === "transcript") {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, drawerOpen]);

  // Clean up audio/speech listeners and any in-flight requests on unmount
  useEffect(() => {
    return () => {
      abortControllerRef.current?.abort();
      recognitionRef.current?.stop();
      stopMicMonitorRef.current?.();
      stopSpeakRef.current?.();
      stopSpeaking();
    };
  }, []);

  const searchWeb = useCallback(async (query: string): Promise<SearchResult[]> => {
    try {
      const res = await fetch(`/api/search?q=${encodeURIComponent(query)}`, {
        signal: abortControllerRef.current?.signal,
      });
      if (!res.ok) return [];
      const data = await res.json();
      return Array.isArray(data.results) ? data.results : [];
    } catch {
      return [];
    }
  }, []);

  const clearMessages = useCallback(() => {
    setMessages([]);
  }, []);

  const deliverReply = useCallback(
    (
      text: string,
      opts?: {
        sources?: SearchResult[];
        skillId?: string;
        endState?: ParticleAgentState;
        audioB64?: string;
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

      if (!voiceEnabled) {
        setState(opts?.endState ?? "idle");
        return;
      }

      stopSpeakRef.current?.();
      setIsSpeaking(true);
      setState("speaking");

      const speechCallbacks = {
        onStart: () => {
          setIsSpeaking(true);
          setState("speaking");
        },
        onLevel: updateAudioLevel,
        onEnd: () => {
          setIsSpeaking(false);
          updateAudioLevel(0);
          setState((current) =>
            current === "speaking" ? opts?.endState ?? "idle" : current
          );
        },
      };

      stopSpeakRef.current = opts?.audioB64
        ? playPcm24kBase64({ audioB64: opts.audioB64, ...speechCallbacks })
        : speakText({ text, ...speechCallbacks });
    },
    [voiceEnabled, updateAudioLevel]
  );

  const handleSubmit = useCallback(
    async (rawText: string) => {
      const text = rawText.trim();
      if (!text) return;

      // Cancel any previous in-flight prompt immediately so new prompts never queue behind old ones
      abortControllerRef.current?.abort();
      const controller = new AbortController();
      abortControllerRef.current = controller;

      // Stop any ongoing speech/listening first
      if (isListening) {
        micSessionRef.current += 1;
        recognitionRef.current?.stop();
        stopMicMonitorRef.current?.();
        stopMicMonitorRef.current = null;
        setIsListening(false);
      }
      stopSpeakRef.current?.();
      stopSpeaking();
      setIsSpeaking(false);
      updateAudioLevel(0);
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

        // 2. On short conversational turns with voice enabled, try Gemini Live PCM audio first
        setState(collectedSources.length ? "analyse" : "thinking");

        if (
          voiceEnabled &&
          backendConnected &&
          collectedSources.length === 0 &&
          text.length <= 240
        ) {
          try {
            const liveRes = await fetch(`${JARVIS_BACKEND_URL}/api/voice/live`, {
              method: "POST",
              headers: { "Content-Type": "application/json" },
              signal: controller.signal,
              body: JSON.stringify({ text }),
            });
            if (controller.signal.aborted) return;
            if (liveRes.ok) {
              const liveData = (await liveRes.json()) as {
                audio_b64?: string;
                reply?: string;
                text?: string;
                model?: string;
              };
              if (liveData.audio_b64) {
                setProviderBadge(liveData.model || "gemini-4-live");
                deliverReply(
                  liveData.reply || liveData.text || "Done.",
                  {
                    audioB64: liveData.audio_b64,
                    endState: "idle",
                  }
                );
                return;
              }
            }
          } catch (err) {
            if (err instanceof DOMException && err.name === "AbortError") return;
            // Fall back to /api/chat + speakText below
          }
        }

        // 3. Ask /api/chat (Backend/Gemini/OpenAI/local synthesizer) + speakText fallback

        const history = messagesRef.current.slice(-6).map((m) => ({
          role: m.role === "assistant" ? ("assistant" as const) : ("user" as const),
          content: m.content,
        }));

        const res = await fetch("/api/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          signal: controller.signal,
          body: JSON.stringify({
            message: text,
            sources: collectedSources,
            history,
          }),
        });

        if (controller.signal.aborted) return;
        if (!res.ok) {
          throw new Error("Chat request failed");
        }

        const data = await res.json();
        if (controller.signal.aborted) return;
        if (data.provider) setProviderBadge(data.provider);

        deliverReply(
          data.reply || "I processed that, though I have nothing extra to add.",
          {
            sources: collectedSources,
            endState: "idle",
          }
        );
      } catch (err) {
        if (err instanceof DOMException && err.name === "AbortError") return;
        setState("error");
        const errText =
          "I ran into an issue reaching my core service. Please try again.";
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
        if (abortControllerRef.current === controller) {
          setIsBusy(false);
        }
      }
    },
    [
      isListening,
      voiceEnabled,
      backendConnected,
      clearMessages,
      searchWeb,
      deliverReply,
      updateAudioLevel,
    ]
  );

  const stopListening = useCallback(() => {
    micSessionRef.current += 1;
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    stopMicMonitorRef.current?.();
    stopMicMonitorRef.current = null;
    setIsListening(false);
    updateAudioLevel(0);
    setInterimText("");
    setState((curr) =>
      curr === "listening" || curr === "voice" ? "idle" : curr
    );
  }, [updateAudioLevel]);

  const toggleListening = useCallback(() => {
    if (isListening) {
      stopListening();
      return;
    }

    if (!isSpeechRecognitionSupported()) {
      setState("error");
      setTimeout(() => setState("idle"), 2400);
      return;
    }

    // Stop speaking if user interrupts JARVIS
    stopSpeakRef.current?.();
    stopSpeaking();
    setIsSpeaking(false);
    updateAudioLevel(0);

    const recognition = createSpeechRecognition();
    if (!recognition) return;

    const sessionId = ++micSessionRef.current;
    recognitionRef.current = recognition;
    setIsListening(true);
    setState("voice");
    setInterimText("");

    let finalTranscript = "";
    let latestTranscript = "";
    let submitted = false;

    const finalize = (text: string) => {
      if (submitted) return;
      submitted = true;
      stopMicMonitorRef.current?.();
      stopMicMonitorRef.current = null;
      setIsListening(false);
      updateAudioLevel(0);
      setInterimText("");
      const cleaned = text.trim();
      if (cleaned) {
        void handleSubmit(cleaned);
      } else {
        setState((curr) =>
          curr === "listening" || curr === "voice" ? "idle" : curr
        );
      }
    };

    recognition.onresult = (event) => {
      if (sessionId !== micSessionRef.current) return;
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
      latestTranscript = (finalTranscript + interim).trim();
      setInterimText(latestTranscript);
      // Fast endpointing: as soon as the browser marks a result final, submit immediately
      if (finalTranscript.trim()) {
        recognition.stop();
        finalize(finalTranscript);
      }
    };

    recognition.onerror = (event) => {
      if (sessionId !== micSessionRef.current) return;
      if (event.error !== "no-speech" && event.error !== "aborted") {
        setState("error");
      }
    };

    recognition.onend = () => {
      if (sessionId !== micSessionRef.current) return;
      finalize(finalTranscript || latestTranscript);
    };

    // Start speech recognition IMMEDIATELY (non-blocking!) so listening begins with zero delay
    try {
      recognition.start();
    } catch {
      stopListening();
      return;
    }

    // Start mic audio level meter in the background (never blocks recognition.start())
    void startMicLevelMonitor((lvl) => {
      if (sessionId === micSessionRef.current) {
        updateAudioLevel(lvl);
      }
    }).then((cleanup) => {
      if (sessionId === micSessionRef.current) {
        stopMicMonitorRef.current = cleanup;
      } else {
        cleanup();
      }
    });
  }, [isListening, stopListening, handleSubmit, updateAudioLevel]);

  // Global Spacebar shortcut to push-to-talk (when not typing in an input)
  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const typing =
        target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable);
      // Sync hard mute / wake hotkeys with the Python backend
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        setCommandOpen((v) => !v);
        return;
      }
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "m") {
        e.preventDefault();
        if (backendState === "MUTED") {
          sendWake();
          void jarvisApi.wake("hotkey");
        } else {
          sendMute();
          void jarvisApi.mute("hotkey");
          stopListening();
          stopSpeakRef.current?.();
          stopSpeaking();
          setIsSpeaking(false);
          setState("asleep");
        }
        return;
      }

      if (typing) return;

      if (e.code === "Space" && !e.repeat) {
        e.preventDefault();
        void toggleListening();
      } else if (e.key === "Escape") {
        if (commandOpen) setCommandOpen(false);
        else if (drawerOpen) setDrawerOpen(null);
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
  }, [
    toggleListening,
    commandOpen,
    drawerOpen,
    isListening,
    isSpeaking,
    stopListening,
    backendState,
    sendMute,
    sendWake,
  ]);

  const activeStateInfo =
    PARTICLE_AGENT_STATES.find((s) => s.id === state) ??
    PARTICLE_AGENT_STATES[0];

  const isActiveGlow =
    state === "voice" ||
    state === "listening" ||
    state === "speaking" ||
    state === "research" ||
    state === "thinking" ||
    state === "analyse";

  return (
    <main className="relative flex h-[100dvh] w-screen flex-col overflow-hidden bg-black text-zinc-100">
      {/* Screen-reader only status updates so the canvas stays 100% pure */}
      <span className="sr-only" aria-live="polite">
        {interimText || `JARVIS state: ${activeStateInfo.label}`}
      </span>

      {/* Full-screen WebGL Particle Agent mascot */}
      <ParticleAgent
        state={state}
        levelRef={state === "voice" && isListening ? audioLevelRef : undefined}
        gazeTarget={gazeTarget}
        className="fixed inset-0 z-0 h-[100dvh] w-screen"
      />

      {/* Top minimal HUD */}
      <header className="pointer-events-none relative z-20 flex items-center justify-between px-5 py-4 sm:px-8 sm:py-6">
        <div className="pointer-events-auto flex items-center gap-2.5">
          <div className="flex items-center gap-2.5 rounded-full border border-white/[0.08] bg-zinc-950/40 px-3.5 py-1.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.08)] backdrop-blur-xl">
            <span
              className={`h-1.5 w-1.5 rounded-full transition-all duration-500 ${
                state === "error"
                  ? "bg-rose-400 shadow-[0_0_10px_rgba(251,113,133,0.95)]"
                  : state === "asleep"
                    ? "bg-zinc-700"
                    : isActiveGlow
                      ? "animate-pulse bg-white shadow-[0_0_12px_rgba(255,255,255,0.95)]"
                      : "bg-zinc-400"
              }`}
            />
            <span className="font-mono text-[11px] font-medium tracking-[0.26em] text-white/95">
              JARVIS
            </span>
          </div>

          <button
            type="button"
            onClick={() => setShowStateBar((v) => !v)}
            title="Toggle particle state controls"
            className={`hidden items-center gap-1.5 rounded-full border px-3 py-1.5 text-[11px] tracking-wide backdrop-blur-xl transition-all sm:flex ${
              showStateBar
                ? "border-white/20 bg-white/12 text-white"
                : "border-white/[0.07] bg-zinc-950/35 text-zinc-400 hover:border-white/18 hover:text-white"
            }`}
          >
            <Sparkles className="h-3 w-3 opacity-80" />
            <span>{activeStateInfo.label}</span>
          </button>
        </div>

        <nav className="pointer-events-auto flex items-center gap-1.5">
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
            className={`flex h-9 w-9 items-center justify-center rounded-full border shadow-[inset_0_1px_0_rgba(255,255,255,0.07)] backdrop-blur-xl transition-all ${
              voiceEnabled
                ? "border-white/[0.09] bg-zinc-950/40 text-zinc-200 hover:border-white/20 hover:bg-white/10 hover:text-white"
                : "border-white/[0.06] bg-zinc-950/30 text-zinc-600 hover:text-zinc-300"
            }`}
          >
            {voiceEnabled ? (
              <Volume2 className="h-3.5 w-3.5" />
            ) : (
              <VolumeX className="h-3.5 w-3.5" />
            )}
          </button>

          <button
            type="button"
            onClick={() => setCommandOpen(true)}
            title="Open Command Center (Ctrl+K)"
            className={`flex h-9 items-center gap-2 rounded-full border px-3.5 text-[11px] tracking-wide shadow-[inset_0_1px_0_rgba(255,255,255,0.07)] backdrop-blur-xl transition-all ${
              commandOpen
                ? "border-white/25 bg-white/14 text-white"
                : "border-white/[0.09] bg-zinc-950/40 text-zinc-300 hover:border-white/20 hover:bg-white/10 hover:text-white"
            }`}
          >
            <LayoutGrid className="h-3.5 w-3.5 opacity-85" />
            <span className="hidden sm:inline">Command</span>
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                backendConnected ? "bg-emerald-400" : "bg-zinc-600"
              }`}
            />
          </button>

          <button
            type="button"
            onClick={() =>
              setDrawerOpen((d) => (d === "transcript" ? null : "transcript"))
            }
            className={`flex h-9 items-center gap-2 rounded-full border px-3.5 text-[11px] tracking-wide shadow-[inset_0_1px_0_rgba(255,255,255,0.07)] backdrop-blur-xl transition-all ${
              drawerOpen === "transcript"
                ? "border-white/25 bg-white/14 text-white"
                : "border-white/[0.09] bg-zinc-950/40 text-zinc-300 hover:border-white/20 hover:bg-white/10 hover:text-white"
            }`}
          >
            <MessageSquareText className="h-3.5 w-3.5 opacity-85" />
            <span className="hidden sm:inline">Transcript</span>
            {messages.length > 0 && (
              <span className="rounded-full bg-white/15 px-1.5 py-0.5 font-mono text-[9px] text-white">
                {messages.length}
              </span>
            )}
          </button>

          <button
            type="button"
            onClick={() =>
              setDrawerOpen((d) => (d === "modules" ? null : "modules"))
            }
            className={`flex h-9 items-center gap-2 rounded-full border px-3.5 text-[11px] tracking-wide shadow-[inset_0_1px_0_rgba(255,255,255,0.07)] backdrop-blur-xl transition-all ${
              drawerOpen === "modules"
                ? "border-white/25 bg-white/14 text-white"
                : "border-white/[0.09] bg-zinc-950/40 text-zinc-300 hover:border-white/20 hover:bg-white/10 hover:text-white"
            }`}
          >
            <Blocks className="h-3.5 w-3.5 opacity-85" />
            <span className="hidden sm:inline">Modules</span>
          </button>
        </nav>
      </header>

      {/* Pure uninterrupted center stage for the particle mascot */}
      <div className="pointer-events-none flex-1" />

      {/* Bottom Floating Command Dock */}
      <footer className="pointer-events-none relative z-20 flex flex-col items-center gap-3 px-4 pb-6 sm:pb-8">
        {/* Optional 12-state radio bar matching the 21st.dev Particle Agent demo */}
        {showStateBar && (
          <div
            role="radiogroup"
            aria-label="Agent state"
            className="pointer-events-auto flex max-w-full flex-wrap justify-center gap-1 rounded-2xl border border-white/[0.09] bg-zinc-950/55 p-1.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.08),0_16px_40px_rgba(0,0,0,0.65)] backdrop-blur-2xl"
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
                className={`rounded-xl px-3 py-1.5 text-[11px] transition-all ${
                  state === item.id
                    ? "bg-white/15 text-white shadow-[inset_0_1px_0_rgba(255,255,255,0.2)]"
                    : "text-white/50 hover:text-white"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        )}

        {/* Quick suggestions — visible only when idle and conversation is empty */}
        {messages.length === 0 && !showStateBar && !isListening && !isSpeaking && !isBusy && (
          <div className="pointer-events-auto flex max-w-2xl flex-wrap justify-center gap-1.5">
            {QUICK_PROMPTS.map((prompt) => (
              <button
                key={prompt}
                type="button"
                onClick={() => void handleSubmit(prompt)}
                className="rounded-full border border-white/[0.08] bg-zinc-950/35 px-3 py-1 text-[11px] text-zinc-400 backdrop-blur-xl transition-all hover:border-white/22 hover:bg-white/[0.08] hover:text-white"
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
          className="pointer-events-auto flex w-full max-w-xl items-center gap-2 rounded-full border border-white/[0.11] bg-zinc-950/50 p-1.5 shadow-[inset_0_1px_0_rgba(255,255,255,0.1),0_20px_50px_rgba(0,0,0,0.72)] backdrop-blur-2xl transition-colors focus-within:border-white/22"
        >
          {/* Voice / Mic trigger with live audioLevel halo */}
          <div className="relative flex shrink-0 items-center justify-center">
            {isListening && (
              <>
                <span
                  aria-hidden="true"
                  className="animate-jarvis-ring pointer-events-none absolute inset-0 rounded-full border border-white/60"
                />
                <span
                  ref={micHaloRef}
                  aria-hidden="true"
                  className="pointer-events-none absolute inset-0 rounded-full bg-white opacity-20 transition-transform duration-75 will-change-transform"
                />
              </>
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
              className={`relative flex h-10 w-10 items-center justify-center rounded-full transition-all duration-200 ${
                isListening
                  ? "bg-white text-black shadow-[0_0_28px_rgba(255,255,255,0.55)]"
                  : "bg-white/[0.08] text-white/90 hover:bg-white/[0.16] hover:text-white"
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
              isListening ? "Listening…" : "Ask JARVIS…"
            }
            aria-label="Message JARVIS"
            className="min-w-0 flex-1 bg-transparent px-2 text-sm text-white placeholder-zinc-500 outline-none"
          />

          {isSpeaking ? (
            <button
              type="button"
              onClick={() => {
                stopSpeakRef.current?.();
                stopSpeaking();
                setIsSpeaking(false);
                updateAudioLevel(0);
                setState("idle");
              }}
              aria-label="Stop speaking"
              title="Stop speaking (Esc)"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white/15 text-white transition-all hover:bg-white/25"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim() || isBusy}
              aria-label="Send message"
              className="flex h-10 w-10 shrink-0 items-center justify-center rounded-full bg-white text-black transition-all hover:scale-[1.03] hover:opacity-95 active:scale-95 disabled:cursor-not-allowed disabled:opacity-25 disabled:hover:scale-100"
            >
              <ArrowUp className="h-4 w-4" />
            </button>
          )}
        </form>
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

                <div className="border-t border-white/[0.07] pt-3">
                  <p className="font-mono text-[10px] uppercase tracking-[0.16em] text-zinc-600">
                    Engine: {providerBadge} · Space to talk · Esc to stop
                  </p>
                </div>
              </div>
            )}
          </div>
        </aside>
      )}
      {/* Full Command Center overlay connecting all backend subsystems */}
      <CommandCenter
        open={commandOpen}
        onClose={() => setCommandOpen(false)}
        connected={backendConnected}
        backendState={backendState}
        focusMode={focusMode}
        events={backendEvents}
        onClearEvents={clearBackendEvents}
        onMute={() => {
          sendMute();
          void jarvisApi.mute("command_center");
        }}
        onWake={() => {
          sendWake();
          void jarvisApi.wake("command_center");
        }}
      />
    </main>
  );
}
