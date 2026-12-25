"use client";

export interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
}

interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: {
    length: number;
    [index: number]: {
      isFinal: boolean;
      0: { transcript: string };
    };
  };
}

declare global {
  interface Window {
    SpeechRecognition?: new () => SpeechRecognitionLike;
    webkitSpeechRecognition?: new () => SpeechRecognitionLike;
  }
}

export function isSpeechRecognitionSupported(): boolean {
  if (typeof window === "undefined") return false;
  return Boolean(window.SpeechRecognition || window.webkitSpeechRecognition);
}

export function createSpeechRecognition(): SpeechRecognitionLike | null {
  if (typeof window === "undefined") return null;
  const Ctor = window.SpeechRecognition || window.webkitSpeechRecognition;
  if (!Ctor) return null;
  const recognition = new Ctor();
  recognition.continuous = false;
  recognition.interimResults = true;
  recognition.lang = "en-US";
  return recognition;
}

/**
 * Starts a lightweight Web Audio microphone level monitor so the ParticleAgent
 * physically pulses with your voice while listening.
 */
export async function startMicLevelMonitor(
  onLevel: (level: number) => void
): Promise<() => void> {
  if (
    typeof navigator === "undefined" ||
    !navigator.mediaDevices?.getUserMedia
  ) {
    return () => {};
  }

  let stream: MediaStream | null = null;
  let audioCtx: AudioContext | null = null;
  let rafId = 0;
  let stopped = false;

  try {
    stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    const AudioContextCtor =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext })
        .webkitAudioContext;
    audioCtx = new AudioContextCtor();
    const source = audioCtx.createMediaStreamSource(stream);
    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.72;
    source.connect(analyser);

    const data = new Uint8Array(analyser.frequencyBinCount);

    const tick = () => {
      if (stopped) return;
      analyser.getByteFrequencyData(data);
      let sum = 0;
      for (let i = 0; i < data.length; i++) {
        sum += data[i];
      }
      const avg = sum / data.length / 255;
      // Boost quiet speech slightly for expressive particle motion
      const normalized = Math.min(1, Math.pow(avg * 2.6, 0.85));
      onLevel(normalized);
      rafId = requestAnimationFrame(tick);
    };
    tick();
  } catch {
    // Mic permission denied or unavailable; silently skip audio meter
  }

  return () => {
    stopped = true;
    cancelAnimationFrame(rafId);
    onLevel(0);
    stream?.getTracks().forEach((track) => track.stop());
    audioCtx?.close().catch(() => {});
  };
}

function pickPreferredVoice(voices: SpeechSynthesisVoice[]): SpeechSynthesisVoice | null {
  if (!voices.length) return null;
  const preferredNames = [
    "Google UK English Male",
    "Google US English",
    "Microsoft Aria",
    "Microsoft Guy",
    "Daniel",
    "Samantha",
    "Alex",
  ];
  for (const name of preferredNames) {
    const found = voices.find((v) => v.name.includes(name));
    if (found) return found;
  }
  return voices.find((v) => v.lang.startsWith("en")) ?? voices[0];
}

export interface SpeakOptions {
  text: string;
  onStart?: () => void;
  onLevel?: (level: number) => void;
  onEnd?: () => void;
}

/**
 * Speaks text via Web Speech API SpeechSynthesis and drives a realistic
 * audioLevel envelope so the ParticleAgent animates in sync with speech.
 */
export function speakText({ text, onStart, onLevel, onEnd }: SpeakOptions): () => void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) {
    onEnd?.();
    return () => {};
  }

  window.speechSynthesis.cancel();

  const utterance = new SpeechSynthesisUtterance(text);
  const voices = window.speechSynthesis.getVoices();
  const voice = pickPreferredVoice(voices);
  if (voice) utterance.voice = voice;
  utterance.rate = 1.02;
  utterance.pitch = 0.96;

  let timer: ReturnType<typeof setInterval> | null = null;
  let finished = false;
  let t = 0;

  const stopMeter = () => {
    if (timer) {
      clearInterval(timer);
      timer = null;
    }
    onLevel?.(0);
  };

  const cleanup = () => {
    if (finished) return;
    finished = true;
    stopMeter();
    onEnd?.();
  };

  utterance.onstart = () => {
    onStart?.();
    timer = setInterval(() => {
      t += 0.16;
      // Smooth speech-like cadence envelope
      const envelope =
        0.28 +
        Math.abs(Math.sin(t * 2.1)) * 0.42 +
        Math.abs(Math.sin(t * 5.7)) * 0.24;
      onLevel?.(Math.min(1, envelope));
    }, 55);
  };

  utterance.onend = cleanup;
  utterance.onerror = cleanup;

  window.speechSynthesis.speak(utterance);

  return () => {
    window.speechSynthesis.cancel();
    cleanup();
  };
}

export function stopSpeaking() {
  if (typeof window !== "undefined" && "speechSynthesis" in window) {
    window.speechSynthesis.cancel();
  }
}
