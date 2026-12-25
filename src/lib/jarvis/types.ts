import type { ParticleAgentState } from "@/components/ui/particle-agent";

export interface SearchResult {
  title: string;
  url: string;
  snippet: string;
  source: string;
}

export interface JarvisMessage {
  id: string;
  role: "user" | "assistant" | "system";
  content: string;
  timestamp: string;
  stateUsed?: ParticleAgentState;
  sources?: SearchResult[];
  skillId?: string;
}

export interface JarvisSkillContext {
  setState: (state: ParticleAgentState) => void;
  clearMessages: () => void;
  searchWeb: (query: string) => Promise<SearchResult[]>;
}

export interface JarvisSkillResult {
  handled: boolean;
  reply?: string;
  state?: ParticleAgentState;
  sources?: SearchResult[];
  spokenText?: string;
}

/**
 * Extensible skill module interface.
 * To add a new feature to JARVIS (timers, weather, smart home, calendar, etc.),
 * register a new JarvisSkill in src/lib/jarvis/skills.ts.
 */
export interface JarvisSkill {
  id: string;
  name: string;
  description: string;
  examples: string[];
  enabled: boolean;
  match: (input: string) => boolean;
  execute: (input: string, ctx: JarvisSkillContext) => Promise<JarvisSkillResult>;
}
