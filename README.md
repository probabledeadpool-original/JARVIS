# JARVIS — Personal Particle Agent

A voice-first AI assistant home page featuring a plain-WebGL faceless particle mascot (`ParticleAgent`), live microphone reactivity, real-time web search, spoken replies (Text-to-Speech), and a modular skill registry ready for future features.

## Quick Start

```bash
npm run dev
```

Open `http://localhost:3000`.

- **Click the mic button** (or press **Space**) to talk.
- **Type a prompt** like `What time is it?`, `Search for James Webb telescope`, or `Switch to thinking mode`.
- **Click the state pill** (top-left) or **Modules** (top-right) to preview all 12 particle states and see installed/planned skills.
- **Click Transcript** (top-right) to view conversation history and clickable web search sources.

## Swapping in the Official 21st.dev Source (Optional)

The `src/components/ui/particle-agent.tsx` component implements the exact public API from `https://21st.dev/@movin/components/particle-agent`:

- `ParticleAgent`
- `PARTICLE_AGENT_STATES`
- `type ParticleAgentState`

Plus an optional `audioLevel?: number` prop (`0..1`) for live mic and speech reactivity. If you sign in on 21st.dev and copy the official source, you can drop it straight into `src/components/ui/particle-agent.tsx`.

## Upgrading Search & Intelligence (Optional)

Everything works **out of the box with zero API keys** (built-in DuckDuckGo + Wikipedia search + local reply synthesis). To upgrade, copy `.env.example` to `.env.local` and fill in any of:

- `GEMINI_API_KEY` or `OPENAI_API_KEY` — full conversational LLM reasoning with live web context injected.
- `TAVILY_API_KEY` or `BRAVE_SEARCH_API_KEY` — higher-depth web search.

## Adding New Features

Register a new `JarvisSkill` inside `src/lib/jarvis/skills.ts`:

```ts
{
  id: "weather",
  name: "Weather",
  description: "Checks local weather.",
  examples: ["what's the weather"],
  enabled: true,
  match: (input) => /\bweather\b/i.test(input),
  execute: async (input, ctx) => {
    ctx.setState("research");
    return { handled: true, reply: "It is 24°C and clear.", state: "idle" };
  },
}
```
