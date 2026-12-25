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

---

# PROJECT J.A.R.V.I.S. — Master Vision, Experience & Feature Blueprint

## 1. What J.A.R.V.I.S. Is
J.A.R.V.I.S. is a **local-first, always-available personal AI operating layer** that sits on top of your OS, your live Chrome browser, your cameras, your communications, and your coding environment.

It is **not** a chatbot in a browser tab. It is an event-driven daemon (`Python / FastAPI` on `localhost:8765`) paired with an ambient desktop HUD (`Node.js / React` on `localhost:3000`, later wrapped in Tauri) and powered by a **multi-model OpenRouter free swarm**. Lightweight local models act as reflexes (wake word, motion/anomaly detection, DOM observation, mute switch), while specialized cloud models handle voice, vision, Chrome takeover, triage, and deep reasoning.

---

## 2. How Using J.A.R.V.I.S. Feels
* **Zero-Friction Presence:** You don't open an app or type a prompt. You just say *"Jarvis"*, and a subtle atmospheric glow wakes up on your screen. It responds in under a second, and you can interrupt it mid-sentence.
* **Already In The Loop:** When you wake it up, it doesn't ask *"How can I help?"*—it already knows what's on your screen, what's in your clipboard, what unread messages actually matter, and what your background coding agents are doing.
* **Fast Brain, Slow Hands:** When you give it a heavy task (*"Check my LMS for the new quiz score and compare it to last month"*), it replies *"On it"* immediately and spins up a background worker while you keep talking or working.
* **Proactive, Never Noisy:** It stays silent through spam, OTPs, and routine logs. It only breaks silence for genuine anomalies (someone at your door, a P1 message from a key person, a coding agent stuck on an error, or a broken build).
* **Instant Vanish (Hard Mute):** One hotkey (`Ctrl+Shift+M`) or *"Jarvis, go silent"* instantly kills all WebSockets, releases every camera handle (turning off webcam LEDs), stops mic capture, pauses watchdogs, and hides the HUD. Your machine returns 100% to normal.

---

## 3. Core System Architecture
* **Frontend HUD (`localhost:3000`):** Ambient floating pill (always-on-top) + Secondary-Monitor Bento Command Center. Deep obsidian/slate dark mode, blur-based glass, state-driven grainy mesh energy gradients, `IBM Plex Mono` telemetry, `Instrument Serif` briefings.
* **Backend Daemon (`localhost:8765`):** FastAPI + WebSocket hub (`/ws/hud`, `/ws/extension`) + Global State Machine (`IDLE`, `ACTIVE`, `WATCHDOG`, `MUTED`).
* **Unified Memory Layer:**
  * **SQLite (`jarvis.db`):** Structured data—`metrics` (scores, grades, PnL, habits), `open_loops` (triaged chats/emails/commitments), `anomaly_events`, and `swarm_jobs`.
  * **Mem0:** Unstructured episodic & relationship memory (who people are, past struggles, preferences, project context).
* **6-Model OpenRouter Free Swarm (with automatic fallback arrays):**
  * **Master Brain & Analytics:** `z-ai/glm-5.3:free` → `nvidia/nemotron-3-ultra-550b-a5b:free`
  * **Live Vision & Chrome Agent:** `nvidia/nemotron-3.5-super-vl:free` → `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free`
  * **Fast Voice & Quick Vision:** `google/gemma-4-26b-a4b-it:free` → `google/gemma-4-31b-it:free`
  * **Background Triage & Routing:** `nvidia/nemotron-3.5-lightning:free` → `liquid/lfm-3-1.7b:free` → `openrouter/free`
  * **Voice & Embeddings:** `inworld/realtime-stt-1.5`, `inworld-ai/realtime-tts-2-flash`, `nvidia/nemotron-3.5-embed-8b`

---

## 4. Core Feature Set

### A. Perception, Vision & Physical World
1. **Offline Wake Word + Full-Duplex Voice:** Local `openWakeWord` listener triggers a live, interruptible voice loop.
2. **Multi-Camera Grid & Watchdog:** Simultaneously reads laptop webcam, USB cameras, and phone IP/RTSP streams via OpenCV. Stitches feeds into a labeled 2x2 grid for vision queries and runs a local `YOLOv8n` + motion-diff loop at 5 FPS—escalating to Vision LLM only when a real anomaly occurs to speak an alert.
3. **Google Lens Visual Search:** Hold any object up to a camera (or crop a screen region) and ask *"What is this?"*—runs reverse visual search (SerpApi Google Lens) and narrates exact product, specs, and pricing.
4. **Rolling Screen Context:** Low-FPS ring buffer of your active screen during `ACTIVE` mode so *"Why is this broken?"* or *"Summarize this"* works with zero manual screenshots.

### B. Browser, Communications & Catch-Up
5. **Live Chrome Takeover (`browser-use` via CDP):** Hooks directly into your real, logged-in Chrome (`--remote-debugging-port=9222`) to navigate, click, fill forms, scrape portals, and manage tabs while streaming live step tickers to your HUD.
6. **Chrome Unread Message Harvester:** Manifest V3 extension using `MutationObserver` on open messaging tabs (Gmail, WhatsApp Web, Discord, Slack) to stream unread messages to `ws://localhost:8765/ws/extension`.
7. **Background Triage & Open-Loop Catch-Up:** Fast background model filters OTPs/newsletters, extracts pending replies, commitments, and deadlines into SQLite, ranks urgency (`P1`–`P5`), and gives you a 10-second briefing on wake-up.

### C. Quantitative Analytics & Self-Tracking
8. **Score & Trend Engine:** Automatically logs measurable scores (course marks, quiz results, LMS grades, workout streaks, portfolio/trading metrics) into SQLite. Runs Pandas math to compute deltas and averages, then fuses the numbers with Mem0 qualitative context (*"Up 12% since last quiz—your new revision flow is working"*).

### D. Mega-Swarm & Agentic Engineering Mode
9. **Voice-to-Swarm Orchestrator:** Say *"Spin up 3 agents on auth, camera UI, and tests."* Jarvis creates isolated `git worktree` directories, launches parallel coding agents, and tracks them in the HUD.
10. **Swarm Watchdog (Stall & Permission Interceptor):** Tails all agent logs in the background; only interrupts you by voice when an agent finishes, hits a `Y/n` permission gate, or loops on the same error 3 times.
11. **Visual QA & Self-Healing UI Loop:** When a frontend agent finishes, Jarvis opens `localhost` via Chrome CDP, checks console/hydration errors, screenshots desktop + mobile viewports, and automatically feeds visual bugs + stack traces back to the agent to fix.
12. **Adversarial Critic-Fixer Loop:** Silent read-only security/code-quality critic audits staged `git` diffs for exposed secrets, broken auth, or race conditions—auto-patching minor issues and escalating real flaws by voice.
13. **Zero-Copy Crash Debugger:** Tails dev servers (`npm run dev`, `uvicorn`). The instant a build crashes or a 500 fires, Jarvis pairs the stack trace with the latest `git diff` so *"What just broke?"* gets an instant fix.

---

## 5. Insane "Moonshot" Features (Push the Limits)

14. **Self-Evolving Tool & Skill Forge:** Tell Jarvis *"Learn how to pull my attendance from the college ERP and make it a permanent tool."* Jarvis uses Chrome CDP to explore the site once, writes a deterministic Python/Playwright script for it, tests it, and dynamically hot-loads it into its own tool registry—turning a 30-second AI browse into a 1-second permanent skill.
15. **Spatial Gesture & Gaze Control:** Use MediaPipe Hands + Face tracking on your webcam while in `ACTIVE` mode. Raise a flat palm to instantly mute/pause Jarvis; point at a monitor to tell it which screen to inspect; pinch-drag in mid-air to switch HUD panels without touching the mouse.
16. **Predictive Pre-Loading ("Anticipation Engine"):** Jarvis learns your daily routines and upcoming calendar/open loops. If you have a meeting in 5 minutes or always check certain charts/repos at 9 PM, Jarvis quietly opens the tabs, pulls the latest context, and has the briefing pre-computed before you even ask.
17. **Overnight Autonomous Sprint Mode:** Before you sleep, give Jarvis a high-level goal (*"Refactor the API layer, write tests, and research 5 competitors"*). It runs a capped, self-healing multi-agent loop overnight, commits to a staging branch, and greets you in the morning with a voice executive summary + visual diff gallery.
18. **Live Meeting / Lecture Ghost Copilot:** Captures system audio + mic during calls or lectures. Silently transcribes, extracts action items into `open_loops`, fact-checks claims in real time on your secondary display, and whispers (via HUD text) sharp questions you can ask.
19. **Cross-Device Phone-to-PC Continuity:** Pair your phone via a lightweight local webhook / Android Notification Listener (Tasker/MacroDroid). Notifications from any phone app stream into Jarvis's triage engine, your phone camera doubles as `CAM 2` over RTSP, and you can trigger PC swarms remotely from your phone.
20. **Flow-State & Focus Guardian:** Combines webcam posture/attention cues + active window tracking. When you're in deep work, Jarvis automatically holds all non-P1 alerts, dims non-essential HUD widgets, and queues a clean catch-up for the moment you take a break.
21. **Real-Time Market / Feed Pulse Watcher:** Background lightweight watcher for custom triggers (price levels, breaking news, repo releases, or specific email senders) that only interrupts you with a synthesized 1-sentence brief when your exact condition hits.
22. **Voice-Controlled OS & Clipboard Memory:** Every URL, error trace, or image you copy is silently indexed in a rolling 24-hour clipboard history. Say *"Find that GitHub link I copied two hours ago and open it in a new worktree"* and it executes immediately.

---

## 6. Build Order (Execution Phases)
* **Phase 1 — The Spine:** Python FastAPI + WebSocket hub (`localhost:8765`), State Machine, OpenRouter Swarm Router, Global Mute Hotkey, and `useJarvisSocket` hook in `localhost:3000`.
* **Phase 2 — Eyes & Voice:** `openWakeWord`, live voice/vision loop, and Multi-Cam OpenCV + MJPEG stream to HUD.
* **Phase 3 — Chrome & Memory:** `browser-use` CDP hook, Manifest V3 Unread Message Extension, Gemini Flash Triage Worker, SQLite (`metrics` + `open_loops`), and Mem0.
* **Phase 4 — Engineering Swarm:** `git worktree` orchestrator, Visual QA loop, Adversarial Critic, and Dev Server log watcher.
* **Phase 5 — Moonshots & Packaging:** Self-evolving tool forge, spatial gestures, phone continuity, and Tauri desktop packaging.
