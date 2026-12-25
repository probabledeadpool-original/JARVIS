"use client";

export interface SpeechRecognitionLike {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  maxAlternatives?: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort?: () => void;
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

  const raw = new Ctor();
  raw.continuous = false;
  raw.interimResults = true;
  raw.lang = "en-US";
  raw.maxAlternatives = 1;

  // Stop/abort-safe wrapper so rapid restarts or late cleanups never throw.
  return {
    get continuous() {
      return raw.continuous;
    },
    set continuous(value: boolean) {
      raw.continuous = value;
    },
    get interimResults() {
      return raw.interimResults;
    },
    set interimResults(value: boolean) {
      raw.interimResults = value;
    },
    get lang() {
      return raw.lang;
    },
    set lang(value: string) {
      raw.lang = value;
    },
    get maxAlternatives() {
      return raw.maxAlternatives;
    },
    set maxAlternatives(value: number | undefined) {
      raw.maxAlternatives = value;
    },
    get onresult() {
      return raw.onresult;
    },
    set onresult(handler: SpeechRecognitionLike["onresult"]) {
      raw.onresult = handler;
    },
    get onerror() {
      return raw.onerror;
    },
    set onerror(handler: SpeechRecognitionLike["onerror"]) {
      raw.onerror = handler;
    },
    get onend() {
      return raw.onend;
    },
    set onend(handler: SpeechRecognitionLike["onend"]) {
      raw.onend = handler;
    },
    start() {
      try {
        raw.start();
      } catch {
        // Ignore InvalidStateError if already started
      }
    },
    stop() {
      try {
        raw.stop();
      } catch {
        // Ignore if already stopped
      }
    },
    abort() {
      try {
        if (typeof raw.abort === "function") {
          raw.abort();
        } else {
          raw.stop();
        }
      } catch {
        // Ignore if already stopped/aborted
      }
    },
  };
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

  const release = () => {
    stopped = true;
    cancelAnimationFrame(rafId);
    rafId = 0;
    onLevel(0);
    if (stream) {
      stream.getTracks().forEach((track) => track.stop());
      stream = null;
    }
    if (audioCtx) {
      const ctx = audioCtx;
      audioCtx = null;
      ctx.close().catch(() => {});
    }
  };

  try {
    const acquired = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });

    if (stopped) {
      acquired.getTracks().forEach((track) => track.stop());
      return release;
    }

    stream = acquired;
    const AudioContextCtor =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext })
        .webkitAudioContext;
    audioCtx = new AudioContextCtor();
    if (audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }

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

  return release;
}

const PREFERRED_VOICE_NAMES = [
  "Google UK English Male",
  "Google US English",
  "Microsoft Aria",
  "Microsoft Guy",
  "Daniel",
  "Samantha",
  "Alex",
];

let cachedVoice: SpeechSynthesisVoice | null = null;
let voicesListenerAttached = false;
let activeSpeakToken = 0;
let pendingSpeakTimer: ReturnType<typeof setTimeout> | null = null;

function pickPreferredVoice(
  voices: SpeechSynthesisVoice[]
): SpeechSynthesisVoice | null {
  if (!voices.length) return null;
  for (const name of PREFERRED_VOICE_NAMES) {
    const found = voices.find((v) => v.name.includes(name));
    if (found) return found;
  }
  return voices.find((v) => v.lang.startsWith("en")) ?? voices[0];
}

function refreshCachedVoice() {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) return;
  const voices = window.speechSynthesis.getVoices();
  if (voices.length) {
    cachedVoice = pickPreferredVoice(voices);
  }
}

/**
 * Pre-warms and caches the preferred SpeechSynthesis voice so speakText()
 * avoids cold getVoices() lookups on every utterance.
 */
export function warmUpVoices(): SpeechSynthesisVoice | null {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) {
    return null;
  }
  if (!voicesListenerAttached) {
    voicesListenerAttached = true;
    try {
      window.speechSynthesis.addEventListener(
        "voiceschanged",
        refreshCachedVoice
      );
    } catch {
      // Fallback for older implementations without addEventListener
    }
  }
  refreshCachedVoice();
  return cachedVoice;
}

function clearPendingSpeakTimer() {
  if (pendingSpeakTimer !== null) {
    clearTimeout(pendingSpeakTimer);
    pendingSpeakTimer = null;
  }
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
export function speakText({
  text,
  onStart,
  onLevel,
  onEnd,
}: SpeakOptions): () => void {
  if (typeof window === "undefined" || !("speechSynthesis" in window)) {
    onEnd?.();
    return () => {};
  }

  const synth = window.speechSynthesis;
  const token = ++activeSpeakToken;
  clearPendingSpeakTimer();

  const needsCancel = synth.speaking || synth.pending;
  if (needsCancel) {
    synth.cancel();
  }

  const utterance = new SpeechSynthesisUtterance(text);
  const voice = cachedVoice ?? warmUpVoices();
  if (voice) utterance.voice = voice;
  utterance.rate = 1.06;
  utterance.pitch = 0.98;

  let meterTimer: ReturnType<typeof setInterval> | null = null;
  let fallbackStartTimer: ReturnType<typeof setTimeout> | null = null;
  let started = false;
  let finished = false;
  let t = 0;

  const stopTimers = () => {
    if (fallbackStartTimer !== null) {
      clearTimeout(fallbackStartTimer);
      fallbackStartTimer = null;
    }
    if (meterTimer !== null) {
      clearInterval(meterTimer);
      meterTimer = null;
    }
  };

  const cleanup = () => {
    if (finished) return;
    finished = true;
    stopTimers();
    if (token === activeSpeakToken) {
      clearPendingSpeakTimer();
    }
    onLevel?.(0);
    onEnd?.();
  };

  const startMeter = () => {
    if (finished || started || token !== activeSpeakToken) return;
    started = true;
    if (fallbackStartTimer !== null) {
      clearTimeout(fallbackStartTimer);
      fallbackStartTimer = null;
    }
    onStart?.();
    // Emit immediately so the visual pulse responds with zero interval delay
    const initialEnvelope =
      0.28 +
      Math.abs(Math.sin(t * 2.1)) * 0.42 +
      Math.abs(Math.sin(t * 5.7)) * 0.24;
    onLevel?.(Math.min(1, initialEnvelope));
    meterTimer = setInterval(() => {
      if (finished || token !== activeSpeakToken) {
        stopTimers();
        return;
      }
      t += 0.16;
      // Smooth speech-like cadence envelope
      const envelope =
        0.28 +
        Math.abs(Math.sin(t * 2.1)) * 0.42 +
        Math.abs(Math.sin(t * 5.7)) * 0.24;
      onLevel?.(Math.min(1, envelope));
    }, 55);
  };

  utterance.onstart = startMeter;
  utterance.onend = cleanup;
  utterance.onerror = cleanup;

  const doSpeak = () => {
    pendingSpeakTimer = null;
    if (finished || token !== activeSpeakToken) return;
    synth.speak(utterance);
    // Fallback in case onstart fires late or is skipped by the browser
    fallbackStartTimer = setTimeout(() => {
      if (!finished && !started && token === activeSpeakToken) {
        startMeter();
      }
    }, 180);
  };

  if (needsCancel) {
    // Avoid Chromium/Edge cancel()+speak() stall/drop by deferring briefly
    pendingSpeakTimer = setTimeout(doSpeak, 15);
  } else {
    doSpeak();
  }

  return () => {
    if (token === activeSpeakToken) {
      activeSpeakToken++;
      clearPendingSpeakTimer();
      if (synth.speaking || synth.pending) {
        synth.cancel();
      }
    }
    cleanup();
  };
}

export interface PlayPcmOptions {
  audioB64: string;
  sampleRate?: number;
  onStart?: () => void;
  onLevel?: (level: number) => void;
  onEnd?: () => void;
}

/**
 * Plays 24kHz 16-bit little-endian signed PCM audio (e.g., from models/gemini-4-live)
 * via Web Audio API and drives a real-time audioLevel envelope.
 */
export function playPcm24kBase64({
  audioB64,
  sampleRate = 24000,
  onStart,
  onLevel,
  onEnd,
}: PlayPcmOptions): () => void {
  if (typeof window === "undefined" || !audioB64) {
    onEnd?.();
    return () => {};
  }

  const token = ++activeSpeakToken;
  clearPendingSpeakTimer();
  if ("speechSynthesis" in window) {
    const synth = window.speechSynthesis;
    if (synth.speaking || synth.pending) synth.cancel();
  }

  let audioCtx: AudioContext | null = null;
  let source: AudioBufferSourceNode | null = null;
  let rafId = 0;
  let finished = false;

  const cleanup = () => {
    if (finished) return;
    finished = true;
    cancelAnimationFrame(rafId);
    rafId = 0;
    if (source) {
      try {
        source.onended = null;
        source.stop();
      } catch {
        // Ignore if already stopped
      }
      source.disconnect();
      source = null;
    }
    if (audioCtx) {
      const ctx = audioCtx;
      audioCtx = null;
      ctx.close().catch(() => {});
    }
    onLevel?.(0);
    onEnd?.();
  };

  try {
    const binary = atob(audioB64);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }

    const sampleCount = Math.floor(bytes.length / 2);
    if (sampleCount === 0) {
      cleanup();
      return () => {};
    }

    const float32 = new Float32Array(sampleCount);
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    for (let i = 0; i < sampleCount; i++) {
      float32[i] = view.getInt16(i * 2, true) / 32768;
    }

    const AudioContextCtor =
      window.AudioContext ||
      (window as unknown as { webkitAudioContext: typeof AudioContext })
        .webkitAudioContext;
    audioCtx = new AudioContextCtor();
    if (audioCtx.state === "suspended") {
      audioCtx.resume().catch(() => {});
    }

    const buffer = audioCtx.createBuffer(1, sampleCount, sampleRate);
    buffer.getChannelData(0).set(float32);

    source = audioCtx.createBufferSource();
    source.buffer = buffer;

    const analyser = audioCtx.createAnalyser();
    analyser.fftSize = 256;
    analyser.smoothingTimeConstant = 0.72;
    source.connect(analyser);
    analyser.connect(audioCtx.destination);

    const freqData = new Uint8Array(analyser.frequencyBinCount);
    const tick = () => {
      if (finished || token !== activeSpeakToken) {
        cleanup();
        return;
      }
      analyser.getByteFrequencyData(freqData);
      let sum = 0;
      for (let i = 0; i < freqData.length; i++) {
        sum += freqData[i];
      }
      const avg = sum / freqData.length / 255;
      onLevel?.(Math.min(1, Math.pow(avg * 2.6, 0.85)));
      rafId = requestAnimationFrame(tick);
    };

    source.onended = cleanup;
    onStart?.();
    source.start(0);
    tick();
  } catch {
    cleanup();
  }

  return () => {
    if (token === activeSpeakToken) {
      activeSpeakToken++;
    }
    cleanup();
  };
}

export function stopSpeaking() {
  activeSpeakToken++;
  clearPendingSpeakTimer();
  if (typeof window !== "undefined" && "speechSynthesis" in window) {
    const synth = window.speechSynthesis;
    if (synth.speaking || synth.pending) {
      synth.cancel();
    }
  }
}
