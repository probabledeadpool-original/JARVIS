export const JARVIS_BACKEND_URL = (
  process.env.NEXT_PUBLIC_JARVIS_BACKEND_URL || "http://127.0.0.1:8765"
).replace(/\/+$/, "");

export const JARVIS_WS_URL = JARVIS_BACKEND_URL.replace(/^http/, "ws");

const API_TOKEN = process.env.NEXT_PUBLIC_JARVIS_API_TOKEN || "";

export type BackendJarvisState = "IDLE" | "ACTIVE" | "WATCHDOG" | "MUTED";

export interface BackendStateSnapshot {
  state: BackendJarvisState;
  last_reason?: string;
  updated_at?: string;
  focus_mode?: boolean;
  briefing?: unknown;
}

export interface HealthResponse {
  status: string;
  state: BackendJarvisState;
  db_ok: boolean;
  active_ws_connections: number;
  services: {
    voice_running: boolean;
    cameras_running: boolean;
    screen_buffer_running: boolean;
    focus_mode: boolean;
    memory_backend: string;
  };
}

export interface OpenLoopItem {
  id: number;
  source: string;
  title: string;
  sender?: string;
  summary?: string;
  priority: "P1" | "P2" | "P3" | "P4" | "P5";
  status: "open" | "done" | "dismissed";
  due_at?: string | null;
  created_at?: string;
}

export interface MetricItem {
  id?: number;
  category: string;
  name: string;
  value: number;
  unit?: string;
  notes?: string;
  created_at?: string;
}

export interface MemoryItem {
  id?: string | number;
  text: string;
  user_id?: string;
  metadata?: Record<string, unknown>;
  created_at?: string;
}

export interface SwarmJobItem {
  id: number;
  task?: string;
  status: string;
  branch?: string;
  worktree_path?: string;
  pid?: number;
  created_at?: string;
  [key: string]: unknown;
}

export interface ApiResult<T> {
  ok: boolean;
  data?: T;
  error?: string;
  status?: number;
}

async function request<T>(
  path: string,
  options: RequestInit & { timeoutMs?: number } = {}
): Promise<ApiResult<T>> {
  const { timeoutMs = 8000, headers, ...rest } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);

  try {
    const res = await fetch(`${JARVIS_BACKEND_URL}${path}`, {
      ...rest,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...(API_TOKEN ? { "X-Jarvis-Token": API_TOKEN } : {}),
        ...(headers || {}),
      },
    });

    if (!res.ok) {
      let detail = `HTTP ${res.status}`;
      try {
        const errBody = await res.json();
        if (errBody?.detail) detail = String(errBody.detail);
      } catch {
        // ignore JSON parse error
      }
      return { ok: false, error: detail, status: res.status };
    }

    const data = (await res.json()) as T;
    return { ok: true, data, status: res.status };
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      return { ok: false, error: "Backend request timed out" };
    }
    return {
      ok: false,
      error: "Backend offline (start FastAPI on localhost:8765)",
    };
  } finally {
    clearTimeout(timer);
  }
}

function get<T>(path: string, timeoutMs = 5000) {
  return request<T>(path, { method: "GET", timeoutMs });
}

function post<T>(path: string, body?: unknown, timeoutMs = 10000) {
  return request<T>(path, {
    method: "POST",
    body: body !== undefined ? JSON.stringify(body) : undefined,
    timeoutMs,
  });
}

function patch<T>(path: string, body: unknown, timeoutMs = 6000) {
  return request<T>(path, {
    method: "PATCH",
    body: JSON.stringify(body),
    timeoutMs,
  });
}

function del<T>(path: string, timeoutMs = 6000) {
  return request<T>(path, { method: "DELETE", timeoutMs });
}

export const jarvisApi = {
  // Health & Spine State Machine
  health: () => get<HealthResponse>("/health", 2500),
  getState: () => get<BackendStateSnapshot>("/api/state", 2500),
  setState: (state: BackendJarvisState, reason = "hud") =>
    post<BackendStateSnapshot>("/api/state", { state, reason }),
  mute: (reason = "hud_hard_mute") =>
    post<BackendStateSnapshot>("/api/mute", { reason }),
  wake: (reason = "hud_wake") =>
    post<BackendStateSnapshot>("/api/wake", { reason }),

  // Chat & Perception
  chat: (payload: {
    message: string;
    tier?: string;
    include_memory?: boolean;
    include_screen?: boolean;
    temperature?: number;
    max_tokens?: number;
  }) => post<Record<string, unknown>>("/api/chat", payload, 15000),
  voiceTurn: (payload: {
    text?: string;
    audio_b64?: string;
    mime_type?: string;
    wake?: boolean;
  }) => post<Record<string, unknown>>("/api/voice/turn", payload, 15000),
  cameraStreamUrl: () => `${JARVIS_BACKEND_URL}/api/cameras/stream`,
  cameraAnalyze: (payload: {
    camera_id?: string | number;
    image_b64?: string;
    motion_score?: number;
  }) => post<Record<string, unknown>>("/api/cameras/analyze", payload, 15000),
  lensSearch: (payload: {
    image_b64?: string;
    image_url?: string;
    query?: string;
  }) => post<Record<string, unknown>>("/api/lens/search", payload, 15000),
  screenSummarize: (payload: { question?: string; n_frames?: number }) =>
    post<Record<string, unknown>>("/api/screen/summarize", payload, 15000),
  gestureEvent: (payload: {
    gesture_name: string;
    monitor_index?: number;
    gaze_target?: number;
  }) => post<Record<string, unknown>>("/api/gestures/event", payload, 6000),

  // Chrome Browser Bridge & Extension
  browserStatus: () => get<Record<string, unknown>>("/api/browser/status"),
  browserTabs: () =>
    get<{ tabs: Array<Record<string, unknown>> }>("/api/browser/tabs"),
  browserLaunch: (url?: string) =>
    post<Record<string, unknown>>("/api/browser/launch", { url: url || null }),
  browserOpen: (url: string) =>
    post<Record<string, unknown>>("/api/browser/open", { url }),
  browserTask: (payload: {
    goal: string;
    start_url?: string;
    max_steps?: number;
  }) => post<Record<string, unknown>>("/api/browser/task", payload, 30000),
  extensionCommand: (payload: {
    action: string;
    params?: Record<string, unknown>;
    timeout?: number;
  }) =>
    post<Record<string, unknown>>(
      "/api/browser/extension/command",
      payload,
      15000
    ),

  // Open Loops & Briefing
  listOpenLoops: (status?: string) =>
    get<{ items: OpenLoopItem[] }>(
      `/api/open-loops${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  createOpenLoop: (payload: {
    source: string;
    title: string;
    sender?: string;
    summary?: string;
    priority?: "P1" | "P2" | "P3" | "P4" | "P5";
  }) => post<OpenLoopItem>("/api/open-loops", payload),
  updateOpenLoop: (
    id: number,
    payload: Partial<Pick<OpenLoopItem, "title" | "summary" | "priority" | "status">>
  ) => patch<OpenLoopItem>(`/api/open-loops/${id}`, payload),
  getBriefing: (limit = 10) =>
    get<Record<string, unknown>>(`/api/briefing?limit=${limit}`),

  // Analytics & Memory
  listMetrics: (category?: string) =>
    get<{ items: MetricItem[] }>(
      `/api/metrics${category ? `?category=${encodeURIComponent(category)}` : ""}`
    ),
  logMetric: (payload: {
    category: string;
    name: string;
    value: number;
    unit?: string;
    notes?: string;
  }) => post<MetricItem>("/api/metrics", payload),
  metricsTrends: (category?: string, name?: string) => {
    const qs = new URLSearchParams();
    if (category) qs.set("category", category);
    if (name) qs.set("name", name);
    const suffix = qs.toString() ? `?${qs.toString()}` : "";
    return get<Record<string, unknown>>(`/api/metrics/trends${suffix}`);
  },
  getMemory: (q?: string, limit = 20) => {
    const qs = new URLSearchParams({ limit: String(limit) });
    if (q) qs.set("q", q);
    return get<{ items: MemoryItem[]; backend: string }>(
      `/api/memory?${qs.toString()}`
    );
  },
  addMemory: (payload: { text: string; user_id?: string }) =>
    post<MemoryItem>("/api/memory", payload),

  // Engineering Swarm
  listSwarmJobs: (status?: string) =>
    get<{ jobs: SwarmJobItem[] }>(
      `/api/swarm/jobs${status ? `?status=${encodeURIComponent(status)}` : ""}`
    ),
  spawnSwarm: (tasks: string[], command_template?: string) =>
    post<{ jobs: SwarmJobItem[] }>("/api/swarm/spawn", {
      tasks,
      command_template,
    }),
  stopSwarmJob: (id: number) =>
    post<Record<string, unknown>>(`/api/swarm/jobs/${id}/stop`),
  deleteSwarmJob: (id: number) =>
    del<Record<string, unknown>>(`/api/swarm/jobs/${id}`),
  visualQa: (url = "http://localhost:3000") =>
    post<Record<string, unknown>>("/api/swarm/visual-qa", { url }, 25000),
  critic: (diff_text?: string) =>
    post<Record<string, unknown>>("/api/swarm/critic", { diff_text }, 20000),
  crashDebug: (trace_text: string, source_command = "npm run dev") =>
    post<Record<string, unknown>>(
      "/api/swarm/crash-debug",
      { trace_text, source_command },
      20000
    ),

  // Moonshots
  listTools: () =>
    get<{ tools: Array<Record<string, unknown>> }>("/api/tools"),
  forgeTool: (payload: {
    name: string;
    description?: string;
    target_url?: string;
    code?: string;
  }) => post<Record<string, unknown>>("/api/tools/forge", payload, 15000),
  executeTool: (name: string, params: Record<string, unknown> = {}) =>
    post<Record<string, unknown>>(
      `/api/tools/${encodeURIComponent(name)}/execute`,
      { params },
      15000
    ),
  listRoutines: () =>
    get<{ routines: Array<Record<string, unknown>> }>("/api/routines"),
  createRoutine: (payload: {
    title: string;
    cron_or_time: string;
    action_type: string;
    payload?: Record<string, unknown>;
  }) => post<Record<string, unknown>>("/api/routines", payload),
  precomputeRoutines: () =>
    post<{ briefings: unknown[] }>("/api/routines/precompute"),
  startSprint: (goal: string, max_iterations = 5) =>
    post<Record<string, unknown>>("/api/sprint/start", {
      goal,
      max_iterations,
    }),
  meetingStart: (title = "Live Session") =>
    post<Record<string, unknown>>("/api/meeting/start", { title }),
  meetingChunk: (speaker: string, text: string) =>
    post<Record<string, unknown>>("/api/meeting/chunk", { speaker, text }),
  meetingStop: () => post<Record<string, unknown>>("/api/meeting/stop"),
  phoneNotify: (payload: {
    app_name: string;
    title?: string;
    body?: string;
    sender?: string;
  }) => post<Record<string, unknown>>("/api/phone/notify", payload),
  phoneCamera: (rtsp_url: string, label = "CAM 2") =>
    post<Record<string, unknown>>("/api/phone/camera", { rtsp_url, label }),
  phoneCommand: (command: string, payload: Record<string, unknown> = {}) =>
    post<Record<string, unknown>>("/api/phone/command", { command, payload }),
  setFocus: (active: boolean, reason = "deep_work") =>
    post<Record<string, unknown>>("/api/focus", { active, reason }),
  flushFocus: () => post<{ flushed: unknown[]; count: number }>("/api/focus/flush"),
  listPulseRules: () =>
    get<{ rules: Array<Record<string, unknown>> }>("/api/pulse/rules"),
  createPulseRule: (payload: {
    name: string;
    kind: string;
    target: string;
    condition: string;
  }) => post<Record<string, unknown>>("/api/pulse/rules", payload),
  pollPulseRules: () =>
    post<{ results: unknown[]; count: number }>("/api/pulse/poll"),
  listClipboard: (limit = 50) =>
    get<{ items: Array<Record<string, unknown>> }>(
      `/api/clipboard?limit=${limit}`
    ),
  captureClipboard: (content: string, kind?: string) =>
    post<Record<string, unknown>>("/api/clipboard", { content, kind }),
  searchClipboard: (q: string, limit = 10) =>
    get<{ items: Array<Record<string, unknown>> }>(
      `/api/clipboard/search?q=${encodeURIComponent(q)}&limit=${limit}`
    ),

  // Free API Connectors
  connectorsStatus: () =>
    get<Record<string, unknown>>("/api/connectors/status"),
  weather: (city = "Pilani") =>
    get<Record<string, unknown>>(
      `/api/connectors/weather?city=${encodeURIComponent(city)}`
    ),
  connectorSearch: (q: string, maxResults = 5) =>
    get<Record<string, unknown>>(
      `/api/connectors/search?q=${encodeURIComponent(q)}&max_results=${maxResults}`
    ),
  news: (source: "hn" | "devto" | "spaceflight" = "hn", limit = 10) =>
    get<{ source: string; items: Array<Record<string, unknown>> }>(
      `/api/connectors/news?source=${source}&limit=${limit}`
    ),
  crypto: (symbol = "BTCUSDT") =>
    get<Record<string, unknown>>(
      `/api/connectors/crypto?symbol=${encodeURIComponent(symbol)}`
    ),
  stock: (symbol = "AAPL") =>
    get<Record<string, unknown>>(
      `/api/connectors/stock?symbol=${encodeURIComponent(symbol)}`
    ),
  forex: (base = "USD", symbols = "EUR,INR") =>
    get<Record<string, unknown>>(
      `/api/connectors/forex?base=${encodeURIComponent(base)}&symbols=${encodeURIComponent(symbols)}`
    ),
  sendNtfy: (payload: {
    topic: string;
    message: string;
    title?: string;
    priority?: number;
  }) => post<Record<string, unknown>>("/api/connectors/ntfy", payload),

  // Windows OS Control
  osCommand: (text: string) =>
    post<Record<string, unknown>>("/api/os/command", { text }, 12000),
  osWindowAction: (action: string, target?: string, hwnd?: number) =>
    post<Record<string, unknown>>("/api/os/window", {
      action,
      ...(target !== undefined ? { target } : {}),
      ...(hwnd !== undefined ? { hwnd } : {}),
    }),
  osOperateScreen: (instruction: string) =>
    post<Record<string, unknown>>("/api/os/operate", { instruction }, 30000),
  osApps: (refresh = false) =>
    get<{ apps: Array<Record<string, unknown>> }>(
      `/api/os/apps?refresh=${refresh}`
    ),
  osWindows: () =>
    get<{ windows: Array<Record<string, unknown>> }>("/api/os/windows"),
  osStatus: () => get<Record<string, unknown>>("/api/os/status"),
};
