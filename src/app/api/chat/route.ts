import { NextRequest, NextResponse } from "next/server";

interface SearchContextItem {
  title: string;
  url: string;
  snippet: string;
  source: string;
}

interface ChatRequestBody {
  message?: string;
  sources?: SearchContextItem[];
  history?: { role: "user" | "assistant"; content: string }[];
}

const BASE_SYSTEM_PROMPT =
  "You are JARVIS, a calm, sharp, concise voice-first AI assistant. Keep replies natural for text-to-speech (1 to 3 crisp sentences unless the user asks for detail). Avoid markdown clutter like tables or excessive asterisks.";

const GREETING_RE = /^(hi|hello|hey|yo|good (morning|afternoon|evening))\b/;
const IDENTITY_RE = /\b(who are you|what are you|your name)\b/;
const THANKS_RE = /\b(thank you|thanks|appreciate)\b/;
const CAPABILITIES_RE = /\b(what can you do|help|capabilities|features)\b/;
const MULTI_SPACE_RE = /\s{2,}|\r|\n|\t/;
const TRAILING_WORD_RE = /\s+\S*$/;

function buildSystemPrompt(sources: SearchContextItem[]): string {
  if (!sources.length) return BASE_SYSTEM_PROMPT;

  const limit = Math.min(sources.length, 4);
  let formatted = "";
  for (let i = 0; i < limit; i++) {
    const s = sources[i];
    formatted += `${i > 0 ? "\n" : ""}[${i + 1}] ${s.title} (${s.source}): ${s.snippet}`;
  }

  return `${BASE_SYSTEM_PROMPT}\n\nRelevant live web search results:\n${formatted}`;
}

async function callGemini(
  message: string,
  sources: SearchContextItem[],
  history: { role: "user" | "assistant"; content: string }[]
): Promise<string | null> {
  const key = process.env.GEMINI_API_KEY;
  if (!key) return null;

  try {
    const contents = [
      ...history.slice(-6).map((h) => ({
        role: h.role === "assistant" ? "model" : "user",
        parts: [{ text: h.content }],
      })),
      { role: "user", parts: [{ text: message }] },
    ];

    const res = await fetch(
      `https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key=${key}`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        signal: AbortSignal.timeout(6000),
        body: JSON.stringify({
          system_instruction: {
            parts: [{ text: buildSystemPrompt(sources) }],
          },
          contents,
          generationConfig: {
            maxOutputTokens: 200,
            temperature: 0.6,
          },
        }),
      }
    );

    if (!res.ok) return null;
    const data = await res.json();
    const text = data?.candidates?.[0]?.content?.parts?.[0]?.text;
    return typeof text === "string" ? text.trim() : null;
  } catch {
    return null;
  }
}

async function callOpenAI(
  message: string,
  sources: SearchContextItem[],
  history: { role: "user" | "assistant"; content: string }[]
): Promise<string | null> {
  const key = process.env.OPENAI_API_KEY;
  if (!key) return null;

  try {
    const res = await fetch("https://api.openai.com/v1/chat/completions", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${key}`,
      },
      signal: AbortSignal.timeout(6000),
      body: JSON.stringify({
        model: "gpt-4o-mini",
        messages: [
          { role: "system", content: buildSystemPrompt(sources) },
          ...history.slice(-6),
          { role: "user", content: message },
        ],
        max_tokens: 200,
        temperature: 0.6,
      }),
    });

    if (!res.ok) return null;
    const data = await res.json();
    const text = data?.choices?.[0]?.message?.content;
    return typeof text === "string" ? text.trim() : null;
  } catch {
    return null;
  }
}

function synthesizeLocalReply(
  message: string,
  sources: SearchContextItem[]
): string {
  const lower = message.toLowerCase().trim();

  if (GREETING_RE.test(lower)) {
    return "Hello. JARVIS is online and listening. Ask me anything, or tell me to search the web.";
  }

  if (IDENTITY_RE.test(lower)) {
    return "I am JARVIS, your voice-first particle agent. Right now I can listen, react in real time, search the web, speak back, and grow with new skill modules.";
  }

  if (THANKS_RE.test(lower)) {
    return "Always happy to help. Just say the word when you need something else.";
  }

  if (CAPABILITIES_RE.test(lower)) {
    return "I can listen via your microphone, react to your voice with the particle mascot, run live web searches, tell the time, switch visual states, and speak replies aloud. You can also drop in new skill modules or add an LLM API key anytime.";
  }

  if (sources.length > 0) {
    const top = sources[0];
    const trimmed = top.snippet.trim();
    const cleanSnippet = MULTI_SPACE_RE.test(trimmed)
      ? trimmed.replace(/\s+/g, " ")
      : trimmed;
    const shortSnippet =
      cleanSnippet.length > 220
        ? cleanSnippet.slice(0, 217).replace(TRAILING_WORD_RE, "") + "..."
        : cleanSnippet;

    if (sources.length > 1) {
      return `Here is what I found from ${top.source}: ${shortSnippet} I also pulled ${sources.length - 1} more source${
        sources.length > 2 ? "s" : ""
      } in the transcript drawer.`;
    }
    return `According to ${top.source}: ${shortSnippet}`;
  }

  return `I heard "${message}". I could not find a direct web result for that right now, so try asking with "search for..." or connect a Gemini or OpenAI key in .env.local for full open-ended reasoning.`;
}

export async function GET() {
  return NextResponse.json({ ok: true });
}

export async function POST(request: NextRequest) {
  try {
    const body = (await request.json()) as ChatRequestBody;
    const message = body.message?.trim();
    const sources = Array.isArray(body.sources) ? body.sources : [];
    const history = Array.isArray(body.history) ? body.history : [];

    if (!message) {
      return NextResponse.json(
        { reply: "Say or type something for me to work on." },
        { status: 400 }
      );
    }

    const geminiReply = await callGemini(message, sources, history);
    if (geminiReply) {
      return NextResponse.json({ reply: geminiReply, provider: "gemini" });
    }

    const openAiReply = await callOpenAI(message, sources, history);
    if (openAiReply) {
      return NextResponse.json({ reply: openAiReply, provider: "openai" });
    }

    return NextResponse.json({
      reply: synthesizeLocalReply(message, sources),
      provider: "local",
    });
  } catch {
    return NextResponse.json(
      { reply: "Something went wrong while processing that request." },
      { status: 500 }
    );
  }
}
