import {
  PARTICLE_AGENT_STATES,
  type ParticleAgentState,
} from "@/components/ui/particle-agent";
import { JARVIS_BACKEND_URL } from "@/lib/jarvis/backend-client";
import type { JarvisSkill, SearchResult } from "./types";

const STATE_IDS = new Set<string>(PARTICLE_AGENT_STATES.map((s) => s.id));
const API_TOKEN = process.env.NEXT_PUBLIC_JARVIS_API_TOKEN || "";

async function backendRequest<T = Record<string, unknown>>(
  path: string,
  options: { method?: "GET" | "POST"; body?: unknown; timeoutMs?: number } = {}
): Promise<T | null> {
  const { method = "GET", body, timeoutMs = 8000 } = options;
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(`${JARVIS_BACKEND_URL}${path}`, {
      method,
      signal: controller.signal,
      headers: {
        "Content-Type": "application/json",
        ...(API_TOKEN ? { "X-Jarvis-Token": API_TOKEN } : {}),
      },
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
    if (!res.ok) return null;
    return (await res.json()) as T;
  } catch {
    return null;
  } finally {
    clearTimeout(timer);
  }
}

function extractUrlFromInput(input: string): string {
  const urlMatch = input.match(/https?:\/\/[^\s]+/i);
  if (urlMatch) return urlMatch[0];
  const domainMatch = input.match(/\b([a-z0-9-]+\.(?:com|org|net|io|dev|edu|in|co|ai)(?:\/[^\s]*)?)\b/i);
  if (domainMatch) return `https://${domainMatch[1]}`;
  const cleaned = input
    .replace(/^(please\s+)?(open|launch)\s+(a\s+)?(new\s+)?tab\s*(to|for|with)?\s*/i, "")
    .trim();
  if (!cleaned) return "https://www.google.com";
  return `https://www.google.com/search?q=${encodeURIComponent(cleaned)}`;
}

function extractSearchQuery(input: string): string {
  return input
    .replace(
      /^(please\s+)?(jarvis[,\s]+)?(search\s+(the\s+web\s+)?for|look\s+up|google|find\s+(out\s+)?(about)?|research)\s+/i,
      ""
    )
    .replace(/[?.!]+$/, "")
    .trim();
}

/**
 * Central skill registry for JARVIS.
 * Add future capabilities (weather, timers, calendar, home control, code tools,
 * memory, etc.) by appending a new JarvisSkill object to this array.
 */
export const JARVIS_SKILLS: JarvisSkill[] = [
  {
    id: "clear",
    name: "Clear Session",
    description: "Clears the conversation transcript and resets JARVIS to idle.",
    examples: ["clear chat", "reset conversation"],
    enabled: true,
    match: (input) =>
      /\b(clear (chat|history|log|transcript)|reset conversation)\b/i.test(input),
    execute: async (_input, ctx) => {
      ctx.clearMessages();
      ctx.setState("idle");
      return {
        handled: true,
        reply: "Conversation cleared. Standing by.",
        state: "idle",
      };
    },
  },
  {
    id: "time",
    name: "Clock & Date",
    description: "Reads out the current local time and date instantly.",
    examples: ["what time is it", "today's date"],
    enabled: true,
    match: (input) =>
      /\b(what('?s| is) the time|current time|what time is it|what('?s| is) (the |today'?s )?date|what day is it)\b/i.test(
        input
      ),
    execute: async () => {
      const now = new Date();
      const timeStr = now.toLocaleTimeString([], {
        hour: "numeric",
        minute: "2-digit",
      });
      const dateStr = now.toLocaleDateString([], {
        weekday: "long",
        month: "long",
        day: "numeric",
        year: "numeric",
      });
      return {
        handled: true,
        reply: `It is ${timeStr} on ${dateStr}.`,
        state: "speaking",
      };
    },
  },
  {
    id: "state_control",
    name: "Mascot State",
    description: "Switch the particle mascot into any of its 12 visual states.",
    examples: ["switch to thinking", "go to sleep", "wake up"],
    enabled: true,
    match: (input) => {
      const lower = input.toLowerCase();
      if (/\b(go to sleep|sleep mode|stand down)\b/.test(lower)) return true;
      if (/\b(wake up|come back online)\b/.test(lower)) return true;
      return /\b(switch|set|change|show|enter)\b.*\b(idle|listening|thinking|voice|research|review|analyse|analyze|reading|speaking|streaming|error|asleep)\b/i.test(
        lower
      );
    },
    execute: async (input, ctx) => {
      const lower = input.toLowerCase();
      if (/\b(go to sleep|sleep mode|stand down)\b/.test(lower)) {
        ctx.setState("asleep");
        return {
          handled: true,
          reply: "Entering sleep mode. Click the mic or type whenever you need me.",
          state: "asleep",
        };
      }
      if (/\b(wake up|come back online)\b/.test(lower)) {
        ctx.setState("idle");
        return {
          handled: true,
          reply: "Good to be back. How can I help?",
          state: "idle",
        };
      }

      const normalized = lower.replace("analyze", "analyse");
      const matched = Array.from(STATE_IDS).find((id) =>
        new RegExp(`\\b${id}\\b`).test(normalized)
      ) as ParticleAgentState | undefined;

      if (!matched) return { handled: false };

      ctx.setState(matched);
      return {
        handled: true,
        reply: `Switched particle state to ${matched}.`,
        state: matched,
      };
    },
  },
  {
    id: "hard_mute",
    name: "Hard Mute",
    description: "Immediately engages backend hard-mute and puts JARVIS to sleep.",
    examples: ["hard mute", "mute yourself", "go silent"],
    enabled: true,
    match: (input) =>
      /\b(hard mute|mute yourself|shut down mic|go silent|stop listening completely|kill mic)\b/i.test(
        input
      ),
    execute: async (_input, ctx) => {
      await backendRequest("/api/mute", {
        method: "POST",
        body: { reason: "voice_skill" },
        timeoutMs: 4000,
      });
      ctx.setState("asleep");
      return {
        handled: true,
        reply: "Hard mute engaged. Standing down.",
        state: "asleep",
      };
    },
  },
  {
    id: "screen_operate",
    name: "Screen & UI Operator",
    description: "Reads the screen or performs UI clicks, typing, and calculator actions.",
    examples: ["what's on my screen", "click submit", "calculate 42 * 7 in calculator"],
    enabled: true,
    match: (input) =>
      /\b(what('?s| is) on (my |the )?screen|describe (my |the )?screen|read (my |the )?screen)\b/i.test(
        input
      ) ||
      /^(please\s+)?(click|tap|double click|right click|type|enter|press|calculate)\b/i.test(
        input.trim()
      ),
    execute: async (input, ctx) => {
      ctx.setState("analyse");
      const data = await backendRequest<{
        reply?: string;
        summary?: string;
        result?: string;
        message?: string;
      }>("/api/os/operate", {
        method: "POST",
        body: { goal: input, text: input },
        timeoutMs: 15000,
      });
      if (!data) {
        return {
          handled: true,
          reply: "Screen operator is offline. Start the Python backend to enable UI automation.",
          state: "error",
        };
      }
      const reply =
        data.reply || data.summary || data.result || data.message || "Screen operation completed.";
      return {
        handled: true,
        reply: String(reply),
        state: "speaking",
      };
    },
  },
  {
    id: "chrome_takeover",
    name: "Chrome Browser Control",
    description: "Lists tabs, opens URLs, scrolls pages, and reads active page text.",
    examples: ["list my tabs", "open tab youtube.com", "scroll down", "read this page"],
    enabled: true,
    match: (input) =>
      /\b(list( my| open)? tabs|open tabs|what tabs|open (a |new )?tab|scroll (the )?page|scroll (down|up)|read (this |the |active )?page|page text|take over chrome)\b/i.test(
        input
      ),
    execute: async (input, ctx) => {
      ctx.setState("research");
      const lower = input.toLowerCase();

      if (/\b(list|open tabs|what tabs)\b/.test(lower)) {
        const ext = await backendRequest<{
          ok?: boolean;
          result?: { tabs?: Array<{ title?: string; url?: string }> };
          tabs?: Array<{ title?: string; url?: string }>;
        }>("/api/browser/extension/command", {
          method: "POST",
          body: { action: "list_tabs", params: {} },
          timeoutMs: 8000,
        });
        const extTabs = ext?.result?.tabs ?? ext?.tabs;
        if (Array.isArray(extTabs) && extTabs.length > 0) {
          const summary = extTabs
            .slice(0, 5)
            .map((t, i) => `${i + 1}. ${t.title || t.url || "Untitled"}`)
            .join(", ");
          return {
            handled: true,
            reply: `You have ${extTabs.length} open tabs: ${summary}.`,
            state: "speaking",
          };
        }

        const cdp = await backendRequest<{ tabs?: Array<{ title?: string; url?: string }> }>(
          "/api/browser/tabs"
        );
        if (cdp?.tabs?.length) {
          const summary = cdp.tabs
            .slice(0, 5)
            .map((t, i) => `${i + 1}. ${t.title || t.url || "Untitled"}`)
            .join(", ");
          return {
            handled: true,
            reply: `Browser has ${cdp.tabs.length} tabs: ${summary}.`,
            state: "speaking",
          };
        }
        return {
          handled: true,
          reply: "No browser tabs detected. Ensure the Chrome extension or CDP bridge is connected.",
          state: "idle",
        };
      }

      if (/\bopen (a |new )?tab\b/.test(lower)) {
        const url = extractUrlFromInput(input);
        const ext = await backendRequest<{ ok?: boolean }>(
          "/api/browser/extension/command",
          {
            method: "POST",
            body: { action: "open_tab", params: { url } },
            timeoutMs: 8000,
          }
        );
        if (ext?.ok !== false && ext !== null) {
          return {
            handled: true,
            reply: `Opened ${url} in a new tab.`,
            state: "speaking",
          };
        }
        const cdp = await backendRequest("/api/browser/open", {
          method: "POST",
          body: { url },
          timeoutMs: 8000,
        });
        return {
          handled: true,
          reply: cdp
            ? `Opened ${url} in Chrome.`
            : "Could not reach the browser bridge to open that tab.",
          state: cdp ? "speaking" : "error",
        };
      }

      if (/\bscroll\b/.test(lower)) {
        const direction = /\bup\b/.test(lower) ? "up" : "down";
        const ext = await backendRequest<{ ok?: boolean }>(
          "/api/browser/extension/command",
          {
            method: "POST",
            body: { action: "scroll_page", params: { direction, amount: 500 } },
            timeoutMs: 8000,
          }
        );
        if (ext?.ok !== false && ext !== null) {
          return {
            handled: true,
            reply: `Scrolled ${direction} on the active page.`,
            state: "speaking",
          };
        }
        const cdp = await backendRequest("/api/browser/task", {
          method: "POST",
          body: { goal: input },
          timeoutMs: 12000,
        });
        return {
          handled: true,
          reply: cdp ? `Scrolled ${direction}.` : "Browser bridge is offline.",
          state: cdp ? "speaking" : "error",
        };
      }

      if (/\b(read|page text|active page)\b/.test(lower)) {
        const ext = await backendRequest<{
          result?: { title?: string; text?: string };
          text?: string;
        }>("/api/browser/extension/command", {
          method: "POST",
          body: { action: "get_active_page_text", params: {} },
          timeoutMs: 10000,
        });
        const pageText = ext?.result?.text ?? ext?.text;
        if (pageText) {
          const snippet = pageText.replace(/\s+/g, " ").trim().slice(0, 260);
          return {
            handled: true,
            reply: `From ${ext?.result?.title || "the active page"}: ${snippet}`,
            state: "speaking",
          };
        }
        const status = await backendRequest<{ title?: string; url?: string }>(
          "/api/browser/status"
        );
        return {
          handled: true,
          reply: status?.title
            ? `Active tab is ${status.title}.`
            : "Could not read the active page text.",
          state: "speaking",
        };
      }

      const task = await backendRequest<{ result?: string; reply?: string }>(
        "/api/browser/task",
        {
          method: "POST",
          body: { goal: input },
          timeoutMs: 15000,
        }
      );
      return {
        handled: true,
        reply: task?.reply || task?.result || "Browser task dispatched.",
        state: task ? "speaking" : "error",
      };
    },
  },
  {
    id: "os_control",
    name: "Windows OS Control",
    description: "Launches apps, adjusts volume/brightness, and controls Windows.",
    examples: ["open notepad", "volume up", "take a screenshot"],
    enabled: true,
    match: (input) =>
      /\b(open|launch|close|minimize|maximize|switch to|volume|brightness|mute volume|unmute|lock screen|screenshot|battery|wifi)\b/i.test(
        input
      ),
    execute: async (input, ctx) => {
      ctx.setState("thinking");
      const data = await backendRequest<{ reply?: string; message?: string; status?: string }>(
        "/api/os/command",
        {
          method: "POST",
          body: { text: input },
          timeoutMs: 12000,
        }
      );
      if (!data) {
        return {
          handled: true,
          reply: "OS control backend is offline.",
          state: "error",
        };
      }
      return {
        handled: true,
        reply: data.reply || data.message || "Executed OS command.",
        state: "speaking",
      };
    },
  },
  {
    id: "weather",
    name: "Live Weather",
    description: "Fetches live weather via the backend connector.",
    examples: ["what's the weather", "weather in Delhi"],
    enabled: true,
    match: (input) =>
      /\b(weather|forecast|temperature|is it raining|how hot|how cold)\b/i.test(input),
    execute: async (input, ctx) => {
      ctx.setState("research");
      const cityMatch = input.match(/\bin\s+([a-zA-Z\s]{2,30})$/i);
      const city = cityMatch ? cityMatch[1].trim() : "Pilani";
      const data = await backendRequest<{
        city?: string;
        temperature_c?: number;
        temp_c?: number;
        condition?: string;
        description?: string;
        summary?: string;
      }>(`/api/connectors/weather?city=${encodeURIComponent(city)}`);
      if (!data) return { handled: false };
      if (data.summary) {
        return { handled: true, reply: data.summary, state: "speaking" };
      }
      const temp = data.temperature_c ?? data.temp_c;
      const cond = data.condition || data.description || "clear";
      const loc = data.city || city;
      const reply =
        temp !== undefined
          ? `It is currently ${temp} degrees Celsius and ${cond} in ${loc}.`
          : `Weather in ${loc}: ${cond}.`;
      return { handled: true, reply, state: "speaking" };
    },
  },
  {
    id: "markets",
    name: "Markets & Forex",
    description: "Checks live crypto prices and forex exchange rates.",
    examples: ["bitcoin price", "USD to INR exchange rate"],
    enabled: true,
    match: (input) =>
      /\b(bitcoin|btc|eth|ethereum|crypto|forex|exchange rate|usd to inr|dollar to rupee|eur to usd)\b/i.test(
        input
      ),
    execute: async (input, ctx) => {
      ctx.setState("analyse");
      const lower = input.toLowerCase();
      if (/\b(forex|exchange rate|to inr|to usd|to eur|dollar|rupee)\b/.test(lower)) {
        const data = await backendRequest<{
          base?: string;
          rates?: Record<string, number>;
        }>("/api/connectors/forex?base=USD&symbols=EUR,INR");
        if (!data?.rates) return { handled: false };
        const parts = Object.entries(data.rates).map(
          ([cur, val]) => `${val.toFixed(2)} ${cur}`
        );
        return {
          handled: true,
          reply: `1 ${data.base || "USD"} is currently ${parts.join(" and ")}.`,
          state: "speaking",
        };
      }

      const symbol = /\b(eth|ethereum)\b/.test(lower)
        ? "ETHUSDT"
        : /\bsol\b/.test(lower)
          ? "SOLUSDT"
          : "BTCUSDT";
      const data = await backendRequest<{ symbol?: string; price?: string | number }>(
        `/api/connectors/crypto?symbol=${encodeURIComponent(symbol)}`
      );
      if (!data?.price) return { handled: false };
      const numeric = Number(data.price);
      const formatted = Number.isFinite(numeric)
        ? numeric.toLocaleString("en-US", { maximumFractionDigits: 2 })
        : String(data.price);
      return {
        handled: true,
        reply: `${data.symbol || symbol} is trading at $${formatted}.`,
        state: "speaking",
      };
    },
  },
  {
    id: "news_pulse",
    name: "News Pulse",
    description: "Reads top headlines from Hacker News, Dev.to, or Spaceflight.",
    examples: ["hacker news headlines", "tech news pulse", "space news"],
    enabled: true,
    match: (input) =>
      /\b(hacker news|tech news|dev news|space news|top stories|news pulse|headlines)\b/i.test(
        input
      ),
    execute: async (input, ctx) => {
      ctx.setState("reading");
      const lower = input.toLowerCase();
      const source = /\bspace\b/.test(lower)
        ? "spaceflight"
        : /\bdev\b/.test(lower)
          ? "devto"
          : "hn";
      const data = await backendRequest<{
        source?: string;
        items?: Array<{ title?: string }>;
      }>(`/api/connectors/news?source=${source}&limit=5`);
      if (!data?.items?.length) return { handled: false };
      const top = data.items
        .slice(0, 3)
        .map((item, idx) => `${idx + 1}: ${item.title || "Untitled"}`)
        .join(". ");
      return {
        handled: true,
        reply: `Top stories from ${data.source || source}: ${top}.`,
        state: "speaking",
      };
    },
  },
  {
    id: "web_search",
    name: "Web Search",
    description: "Searches the live web via backend connector with DuckDuckGo/Wikipedia fallback.",
    examples: ["search for James Webb telescope", "who invented Python"],
    enabled: true,
    match: (input) => {
      const lower = input.toLowerCase().trim();
      return (
        /\b(search|look up|google|find out|research|tell me about|who is|who was|who invented|what is|what are|when did|where is|latest news)\b/i.test(
          lower
        ) && lower.length > 6
      );
    },
    execute: async (input, ctx) => {
      ctx.setState("research");
      const query = extractSearchQuery(input) || input;
      let results: SearchResult[] = [];

      const connectorData = await backendRequest<{
        results?: Array<{
          title?: string;
          url?: string;
          snippet?: string;
          body?: string;
          source?: string;
        }>;
      }>(`/api/connectors/search?q=${encodeURIComponent(query)}&max_results=5`);

      if (connectorData?.results?.length) {
        results = connectorData.results.map((r) => ({
          title: r.title || query,
          url: r.url || "",
          snippet: r.snippet || r.body || "",
          source: r.source || "web",
        }));
      } else {
        results = await ctx.searchWeb(query);
      }

      if (results.length === 0) {
        return { handled: false, sources: [] };
      }
      // Return sources so the chat API synthesizes a crisp spoken answer
      return {
        handled: false,
        sources: results,
        state: "research",
      };
    },
  },
];

/** Placeholder slots shown in the Modules panel so it's clear where future features plug in */
export const PLANNED_EXTENSION_SLOTS = [
  { id: "memory", name: "Long-term Memory", status: "Ready to wire" },
  { id: "weather", name: "Live Weather", status: "Ready to wire" },
  { id: "timers", name: "Timers & Alarms", status: "Ready to wire" },
  { id: "automation", name: "System Commands", status: "Ready to wire" },
] as const;
