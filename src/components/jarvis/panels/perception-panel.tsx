"use client";

import { useRef, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import {
  Camera,
  Eye,
  Hand,
  Loader2,
  Monitor,
  Play,
  ScanSearch,
  Square,
  Upload,
  VideoOff,
  X,
} from "lucide-react";
import { jarvisApi } from "@/lib/jarvis/backend-client";

export interface PerceptionPanelProps {
  connected?: boolean;
}

const GESTURES = [
  { id: "open_palm", label: "Open Palm", detail: "Pause / Acknowledge" },
  { id: "point", label: "Point", detail: "Select target" },
  { id: "pinch", label: "Pinch", detail: "Grab / Confirm" },
  { id: "wave", label: "Wave", detail: "Dismiss / Cycle" },
  { id: "gaze", label: "Gaze", detail: "Focus monitor" },
] as const;

function formatOutput(data: unknown): string {
  try {
    return JSON.stringify(data, null, 2);
  } catch {
    return String(data);
  }
}

export function PerceptionPanel({ connected }: PerceptionPanelProps) {
  // 1. Live Multi-Camera MJPEG stream viewer
  const [streamActive, setStreamActive] = useState(false);
  const [streamError, setStreamError] = useState<string | null>(null);
  const [streamNonce, setStreamNonce] = useState(0);

  const toggleStream = () => {
    if (streamActive) {
      setStreamActive(false);
      setStreamError(null);
    } else {
      setStreamError(null);
      setStreamNonce((n) => n + 1);
      setStreamActive(true);
    }
  };

  const retryStream = () => {
    setStreamError(null);
    setStreamNonce((n) => n + 1);
    setStreamActive(true);
  };

  const streamUrl = `${jarvisApi.cameraStreamUrl()}?t=${streamNonce}`;

  // 2. Camera Frame Analyze
  const [cameraId, setCameraId] = useState("0");
  const [motionScore, setMotionScore] = useState("0.25");
  const [analyzeLoading, setAnalyzeLoading] = useState(false);
  const [analyzeError, setAnalyzeError] = useState<string | null>(null);
  const [analyzeOutput, setAnalyzeOutput] = useState<Record<string, unknown> | null>(null);

  const handleCameraAnalyze = async (e: FormEvent) => {
    e.preventDefault();
    setAnalyzeError(null);
    setAnalyzeLoading(true);
    try {
      const parsedScore = Number.parseFloat(motionScore);
      const res = await jarvisApi.cameraAnalyze({
        camera_id: cameraId.trim() || "0",
        motion_score: Number.isFinite(parsedScore) ? parsedScore : undefined,
      });
      if (!res.ok) {
        setAnalyzeError(res.error || "Camera analysis failed");
        setAnalyzeOutput(null);
      } else {
        setAnalyzeOutput(res.data || {});
      }
    } catch {
      setAnalyzeError("Unexpected error during camera analysis");
    } finally {
      setAnalyzeLoading(false);
    }
  };

  // 3. Google Lens Visual Search
  const [lensUrl, setLensUrl] = useState("");
  const [lensQuery, setLensQuery] = useState("");
  const [lensFileName, setLensFileName] = useState<string | null>(null);
  const [lensImageB64, setLensImageB64] = useState<string | null>(null);
  const [lensLoading, setLensLoading] = useState(false);
  const [lensError, setLensError] = useState<string | null>(null);
  const [lensOutput, setLensOutput] = useState<Record<string, unknown> | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const handleLensFileChange = (e: ChangeEvent<HTMLInputElement>) => {
    setLensError(null);
    const file = e.target.files?.[0];
    if (!file) {
      setLensFileName(null);
      setLensImageB64(null);
      return;
    }
    if (!file.type.startsWith("image/")) {
      setLensError("Please select a valid image file.");
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      const result = reader.result;
      if (typeof result === "string") {
        setLensImageB64(result);
        setLensFileName(file.name);
      } else {
        setLensError("Failed to read selected image file.");
      }
    };
    reader.onerror = () => {
      setLensError("Failed to read selected image file.");
    };
    reader.readAsDataURL(file);
  };

  const clearLensFile = () => {
    setLensFileName(null);
    setLensImageB64(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleLensSearch = async (e: FormEvent) => {
    e.preventDefault();
    setLensError(null);
    const trimmedUrl = lensUrl.trim();
    const trimmedQuery = lensQuery.trim();
    if (!trimmedUrl && !lensImageB64 && !trimmedQuery) {
      setLensError("Provide an image URL, upload an image, or enter a query.");
      return;
    }
    setLensLoading(true);
    try {
      const res = await jarvisApi.lensSearch({
        image_url: trimmedUrl || undefined,
        image_b64: lensImageB64 || undefined,
        query: trimmedQuery || undefined,
      });
      if (!res.ok) {
        setLensError(res.error || "Visual search failed");
        setLensOutput(null);
      } else {
        setLensOutput(res.data || {});
      }
    } catch {
      setLensError("Unexpected error during visual search");
    } finally {
      setLensLoading(false);
    }
  };

  // 4. Rolling Screen Context Summary
  const [screenQuestion, setScreenQuestion] = useState("");
  const [screenFrames, setScreenFrames] = useState("5");
  const [screenLoading, setScreenLoading] = useState(false);
  const [screenError, setScreenError] = useState<string | null>(null);
  const [screenOutput, setScreenOutput] = useState<Record<string, unknown> | null>(null);

  const handleScreenSummarize = async (e: FormEvent) => {
    e.preventDefault();
    setScreenError(null);
    setScreenLoading(true);
    try {
      const parsedFrames = Number.parseInt(screenFrames, 10);
      const res = await jarvisApi.screenSummarize({
        question: screenQuestion.trim() || undefined,
        n_frames:
          Number.isFinite(parsedFrames) && parsedFrames > 0
            ? parsedFrames
            : undefined,
      });
      if (!res.ok) {
        setScreenError(res.error || "Screen summary failed");
        setScreenOutput(null);
      } else {
        setScreenOutput(res.data || {});
      }
    } catch {
      setScreenError("Unexpected error summarizing screen context");
    } finally {
      setScreenLoading(false);
    }
  };

  // 5. Spatial Gesture Event simulator
  const [activeGesture, setActiveGesture] = useState<string | null>(null);
  const [monitorIndex, setMonitorIndex] = useState("0");
  const [gestureError, setGestureError] = useState<string | null>(null);
  const [gestureOutput, setGestureOutput] = useState<Record<string, unknown> | null>(null);

  const handleGesture = async (gestureName: string) => {
    setGestureError(null);
    setActiveGesture(gestureName);
    try {
      const parsedMonitor = Number.parseInt(monitorIndex, 10);
      const idx =
        Number.isFinite(parsedMonitor) && parsedMonitor >= 0
          ? parsedMonitor
          : 0;
      const res = await jarvisApi.gestureEvent({
        gesture_name: gestureName,
        monitor_index: idx,
        gaze_target: gestureName === "gaze" ? idx : undefined,
      });
      if (!res.ok) {
        setGestureError(res.error || `Gesture '${gestureName}' dispatch failed`);
        setGestureOutput(null);
      } else {
        setGestureOutput(res.data || {});
      }
    } catch {
      setGestureError(`Unexpected error dispatching '${gestureName}'`);
    } finally {
      setActiveGesture(null);
    }
  };

  return (
    <div className="space-y-4">
      {/* Status Banner */}
      {connected === false && (
        <div className="rounded-xl border border-amber-400/20 bg-amber-400/[0.06] px-3 py-2 text-[11px] text-amber-200/90">
          Backend appears offline. Preview stays paused until you start it;
          requests will report connection errors inline.
        </div>
      )}

      {/* 1. Live Multi-Camera MJPEG Stream Viewer */}
      <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Camera className="h-4 w-4 text-zinc-300" />
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                Live Multi-Camera Stream
              </h3>
              <p className="text-[11px] text-zinc-500">
                MJPEG feed from backend camera hub
              </p>
            </div>
          </div>
          <div className="flex items-center gap-2">
            {streamActive && streamError && (
              <button
                type="button"
                onClick={retryStream}
                className="rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white"
              >
                Retry
              </button>
            )}
            <button
              type="button"
              onClick={toggleStream}
              className={
                streamActive
                  ? "inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white"
                  : "inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
              }
            >
              {streamActive ? (
                <>
                  <Square className="h-3 w-3" />
                  Stop Preview
                </>
              ) : (
                <>
                  <Play className="h-3 w-3" />
                  Start Preview
                </>
              )}
            </button>
          </div>
        </div>

        <div className="relative flex aspect-video w-full items-center justify-center overflow-hidden rounded-xl border border-white/[0.08] bg-black/50">
          {!streamActive ? (
            <div className="flex flex-col items-center gap-2 px-4 text-center">
              <Eye className="h-6 w-6 text-zinc-600" />
              <p className="text-xs text-zinc-400">Preview paused</p>
              <p className="max-w-xs text-[11px] text-zinc-600">
                Click &ldquo;Start Preview&rdquo; to connect to the live MJPEG
                camera stream without polling while offline.
              </p>
            </div>
          ) : streamError ? (
            <div className="flex flex-col items-center gap-2 px-4 text-center">
              <VideoOff className="h-6 w-6 text-zinc-500" />
              <p className="text-xs text-zinc-300">{streamError}</p>
              <p className="max-w-sm text-[11px] text-zinc-500">
                Ensure the JARVIS FastAPI backend is running on localhost:8765
                with camera capture enabled.
              </p>
            </div>
          ) : (
            <img
              key={streamNonce}
              src={streamUrl}
              alt="Live Multi-Camera MJPEG Stream"
              className="h-full w-full object-contain"
              onError={() =>
                setStreamError(
                  "Camera stream unavailable — backend offline or no active camera feed."
                )
              }
            />
          )}
        </div>
      </section>

      {/* Grid for Analysis & Search */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* 2. Camera Frame Analyze */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center gap-2">
            <Camera className="h-4 w-4 text-zinc-300" />
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                Camera Frame Analyze
              </h3>
              <p className="text-[11px] text-zinc-500">
                Trigger scene analysis for a specific camera and motion score
              </p>
            </div>
          </div>

          <form onSubmit={handleCameraAnalyze} className="space-y-3">
            <div className="grid grid-cols-2 gap-2.5">
              <label className="block space-y-1">
                <span className="text-[11px] text-zinc-400">camera_id</span>
                <input
                  type="text"
                  value={cameraId}
                  onChange={(e) => setCameraId(e.target.value)}
                  placeholder="0"
                  className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] text-zinc-400">motion_score</span>
                <input
                  type="number"
                  step="0.01"
                  min="0"
                  max="1"
                  value={motionScore}
                  onChange={(e) => setMotionScore(e.target.value)}
                  placeholder="0.25"
                  className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
                />
              </label>
            </div>

            <button
              type="submit"
              disabled={analyzeLoading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {analyzeLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Analyze Frame
            </button>
          </form>

          {analyzeError && (
            <p className="mt-3 text-xs text-red-400">{analyzeError}</p>
          )}

          <div className="mt-3">
            {analyzeOutput ? (
              <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                {formatOutput(analyzeOutput)}
              </pre>
            ) : (
              !analyzeError && (
                <p className="rounded-xl bg-black/30 px-3 py-2 text-[11px] text-zinc-500">
                  No frame analysis output yet.
                </p>
              )
            )}
          </div>
        </section>

        {/* 3. Google Lens Visual Search */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center gap-2">
            <ScanSearch className="h-4 w-4 text-zinc-300" />
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                Google Lens Visual Search
              </h3>
              <p className="text-[11px] text-zinc-500">
                Search by image URL, optional file upload, and query
              </p>
            </div>
          </div>

          <form onSubmit={handleLensSearch} className="space-y-3">
            <label className="block space-y-1">
              <span className="text-[11px] text-zinc-400">image_url</span>
              <input
                type="url"
                value={lensUrl}
                onChange={(e) => setLensUrl(e.target.value)}
                placeholder="https://example.com/object.jpg"
                className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
            </label>

            <label className="block space-y-1">
              <span className="text-[11px] text-zinc-400">query</span>
              <input
                type="text"
                value={lensQuery}
                onChange={(e) => setLensQuery(e.target.value)}
                placeholder="What is this device or part?"
                className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
            </label>

            <div className="flex flex-wrap items-center gap-2">
              <input
                ref={fileInputRef}
                type="file"
                accept="image/*"
                onChange={handleLensFileChange}
                className="hidden"
              />
              <button
                type="button"
                onClick={() => fileInputRef.current?.click()}
                className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white"
              >
                <Upload className="h-3.5 w-3.5" />
                Upload Image
              </button>
              {lensFileName && (
                <span className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.08] bg-black/40 px-2.5 py-1 text-[11px] text-zinc-300">
                  <span className="max-w-[140px] truncate">{lensFileName}</span>
                  <button
                    type="button"
                    onClick={clearLensFile}
                    aria-label="Remove uploaded image"
                    className="text-zinc-500 hover:text-white"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              )}
            </div>

            <button
              type="submit"
              disabled={lensLoading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {lensLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Run Visual Search
            </button>
          </form>

          {lensError && (
            <p className="mt-3 text-xs text-red-400">{lensError}</p>
          )}

          <div className="mt-3">
            {lensOutput ? (
              <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                {formatOutput(lensOutput)}
              </pre>
            ) : (
              !lensError && (
                <p className="rounded-xl bg-black/30 px-3 py-2 text-[11px] text-zinc-500">
                  No visual search results yet.
                </p>
              )
            )}
          </div>
        </section>
      </div>

      {/* Grid for Screen Context & Gestures */}
      <div className="grid gap-4 lg:grid-cols-2">
        {/* 4. Rolling Screen Context Summary */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex items-center gap-2">
            <Monitor className="h-4 w-4 text-zinc-300" />
            <div>
              <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                Rolling Screen Context Summary
              </h3>
              <p className="text-[11px] text-zinc-500">
                Query the recent screen frame buffer
              </p>
            </div>
          </div>

          <form onSubmit={handleScreenSummarize} className="space-y-3">
            <div className="grid grid-cols-[1fr_92px] gap-2.5">
              <label className="block space-y-1">
                <span className="text-[11px] text-zinc-400">question</span>
                <input
                  type="text"
                  value={screenQuestion}
                  onChange={(e) => setScreenQuestion(e.target.value)}
                  placeholder="What was I working on?"
                  className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
                />
              </label>
              <label className="block space-y-1">
                <span className="text-[11px] text-zinc-400">n_frames</span>
                <input
                  type="number"
                  min="1"
                  max="60"
                  value={screenFrames}
                  onChange={(e) => setScreenFrames(e.target.value)}
                  className="w-full rounded-xl border border-white/[0.1] bg-black/40 px-3 py-2 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
                />
              </label>
            </div>

            <button
              type="submit"
              disabled={screenLoading}
              className="inline-flex items-center gap-1.5 rounded-xl bg-white px-3.5 py-2 text-xs font-medium text-black transition-opacity hover:opacity-90 disabled:opacity-35"
            >
              {screenLoading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              Summarize Screen
            </button>
          </form>

          {screenError && (
            <p className="mt-3 text-xs text-red-400">{screenError}</p>
          )}

          <div className="mt-3">
            {screenOutput ? (
              <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                {formatOutput(screenOutput)}
              </pre>
            ) : (
              !screenError && (
                <p className="rounded-xl bg-black/30 px-3 py-2 text-[11px] text-zinc-500">
                  No screen summary generated yet.
                </p>
              )
            )}
          </div>
        </section>

        {/* 5. Spatial Gesture Event Simulator */}
        <section className="rounded-2xl border border-white/[0.08] bg-white/[0.025] p-4">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Hand className="h-4 w-4 text-zinc-300" />
              <div>
                <h3 className="text-xs font-semibold uppercase tracking-wider text-zinc-200">
                  Spatial Gesture Event Simulator
                </h3>
                <p className="text-[11px] text-zinc-500">
                  Dispatch synthetic hand/gaze events to the backend
                </p>
              </div>
            </div>
            <label className="flex items-center gap-1.5">
              <span className="text-[11px] text-zinc-500">Monitor</span>
              <input
                type="number"
                min="0"
                max="7"
                value={monitorIndex}
                onChange={(e) => setMonitorIndex(e.target.value)}
                className="w-14 rounded-xl border border-white/[0.1] bg-black/40 px-2.5 py-1.5 text-xs text-white placeholder-zinc-500 outline-none focus:border-white/25"
              />
            </label>
          </div>

          <div className="flex flex-wrap gap-2">
            {GESTURES.map((g) => {
              const busy = activeGesture === g.id;
              return (
                <button
                  key={g.id}
                  type="button"
                  disabled={activeGesture !== null}
                  onClick={() => handleGesture(g.id)}
                  title={g.detail}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-white/[0.1] bg-white/[0.05] px-3 py-1.5 text-xs text-zinc-200 hover:bg-white/10 hover:text-white disabled:opacity-40"
                >
                  {busy && <Loader2 className="h-3 w-3 animate-spin" />}
                  {g.label}
                </button>
              );
            })}
          </div>

          {gestureError && (
            <p className="mt-3 text-xs text-red-400">{gestureError}</p>
          )}

          <div className="mt-3">
            {gestureOutput ? (
              <pre className="jarvis-scroll max-h-48 overflow-auto rounded-xl bg-black/50 p-3 font-mono text-[11px] text-zinc-300">
                {formatOutput(gestureOutput)}
              </pre>
            ) : (
              !gestureError && (
                <p className="rounded-xl bg-black/30 px-3 py-2 text-[11px] text-zinc-500">
                  Trigger a gesture button to simulate a spatial event.
                </p>
              )
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
