import {
  PARTICLE_AGENT_STATES,
  type ParticleAgentState,
} from "@/components/ui/particle-agent";
import type { JarvisSkill } from "./types";

const STATE_IDS = new Set<string>(PARTICLE_AGENT_STATES.map((s) => s.id));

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
    id: "web_search",
    name: "Web Search",
    description: "Searches the live web via DuckDuckGo & Wikipedia (or Tavily/Brave with keys).",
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
      const results = await ctx.searchWeb(query);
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
