"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  JARVIS_WS_URL,
  type BackendJarvisState,
} from "@/lib/jarvis/backend-client";

export interface JarvisHudEvent {
  id: string;
  type: string;
  timestamp: string;
  payload: Record<string, unknown>;
}

export interface GazeTargetState {
  x: number;
  y: number;
  detected: boolean;
}

export interface UseJarvisSocketResult {
  connected: boolean;
  backendState: BackendJarvisState;
  focusMode: boolean;
  gazeTarget: GazeTargetState | null;
  events: JarvisHudEvent[];
  sendMute: () => void;
  sendWake: () => void;
  sendPing: () => void;
  clearEvents: () => void;
}

const API_TOKEN = process.env.NEXT_PUBLIC_JARVIS_API_TOKEN || "";

/**
 * Live WebSocket bridge to the PROJECT J.A.R.V.I.S. FastAPI daemon (`localhost:8765/ws/hud`).
 * Automatically reconnects with gentle backoff and fails silently when the backend is offline,
 * keeping the standalone frontend fast and zero-error.
 */
export function useJarvisSocket(): UseJarvisSocketResult {
  const [connected, setConnected] = useState(false);
  const [backendState, setBackendState] = useState<BackendJarvisState>("IDLE");
  const [focusMode, setFocusMode] = useState(false);
  const [gazeTarget, setGazeTarget] = useState<GazeTargetState | null>(null);
  const [events, setEvents] = useState<JarvisHudEvent[]>([]);
  const wsRef = useRef<WebSocket | null>(null);
  const retryRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const stoppedRef = useRef(false);
  const retryDelayRef = useRef(2000);

  useEffect(() => {
    stoppedRef.current = false;

    const connect = () => {
      if (stoppedRef.current || typeof window === "undefined") return;
      const tokenQuery = API_TOKEN
        ? `?token=${encodeURIComponent(API_TOKEN)}`
        : "";

      let ws: WebSocket;
      try {
        ws = new WebSocket(`${JARVIS_WS_URL}/ws/hud${tokenQuery}`);
      } catch {
        retryRef.current = setTimeout(connect, retryDelayRef.current);
        return;
      }

      wsRef.current = ws;

      ws.onopen = () => {
        if (stoppedRef.current) {
          ws.close();
          return;
        }
        setConnected(true);
        retryDelayRef.current = 2000;
      };

      ws.onmessage = (evt) => {
        try {
          const data = JSON.parse(String(evt.data)) as Record<string, unknown>;
          const type = String(data.type || "event");

          if (
            data.state === "IDLE" ||
            data.state === "ACTIVE" ||
            data.state === "WATCHDOG" ||
            data.state === "MUTED"
          ) {
            setBackendState(data.state);
          }

          if (typeof data.focus_mode === "boolean") {
            setFocusMode(data.focus_mode);
          }

          if (type === "HARD_MUTE" || data.state === "MUTED") {
            setGazeTarget(null);
          } else if (type === "SYSTEM_STATUS") {
            const nested = data.payload as Record<string, unknown> | undefined;
            const rawGaze = (data.gaze_target ?? nested?.gaze_target) as
              | Record<string, unknown>
              | undefined;
            if (rawGaze && typeof rawGaze === "object") {
              setGazeTarget({
                x: typeof rawGaze.x === "number" ? rawGaze.x : 0,
                y: typeof rawGaze.y === "number" ? rawGaze.y : 0,
                detected: Boolean(rawGaze.detected),
              });
            }
          }

          if (type !== "pong") {
            setEvents((prev) => [
              {
                id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
                type,
                timestamp: new Date().toLocaleTimeString([], {
                  hour: "numeric",
                  minute: "2-digit",
                  second: "2-digit",
                }),
                payload: data,
              },
              ...prev.slice(0, 49),
            ]);
          }
        } catch {
          // ignore malformed frames
        }
      };

      ws.onerror = () => {
        // Closed handler performs reconnect without console spam
      };

      ws.onclose = () => {
        setConnected(false);
        wsRef.current = null;
        if (!stoppedRef.current) {
          const delay = retryDelayRef.current;
          retryDelayRef.current = Math.min(12000, Math.round(delay * 1.4));
          retryRef.current = setTimeout(connect, delay);
        }
      };
    };

    connect();

    return () => {
      stoppedRef.current = true;
      if (retryRef.current) clearTimeout(retryRef.current);
      wsRef.current?.close();
      wsRef.current = null;
    };
  }, []);

  const send = useCallback((msg: Record<string, unknown>) => {
    const ws = wsRef.current;
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(msg));
    }
  }, []);

  return {
    connected,
    backendState,
    focusMode,
    gazeTarget,
    events,
    sendMute: useCallback(() => send({ type: "mute" }), [send]),
    sendWake: useCallback(() => send({ type: "wake" }), [send]),
    sendPing: useCallback(() => send({ type: "ping" }), [send]),
    clearEvents: useCallback(() => setEvents([]), []),
  };
}
