import { useEffect, useRef, useState } from "react";

const MAX_SECONDS = 20; // a shopping list never needs longer, and it keeps the upload small

/** "I need milk, eggs, and pasta." -> ["milk", "eggs", "pasta"]. Only a first guess: the shopper edits it anyway. */
export function transcriptToItems(text: string): string[] {
  return text
    .split(/[,;.\n]+/)
    .map((part) => part.trim().replace(/^(?:and\s+)?(?:i\s+(?:need|want)|get\s+me|add|please|some)\s+/i, "").replace(/\s+please$/i, "").replace(/^and\s+/i, "").trim())
    .filter(Boolean);
}

type Phase = "idle" | "recording" | "sending";

/** A mic button: record, send to the server's /api/transcribe (ElevenLabs), hand back the items. Typing always still works. */
export function Mic({ disabled, onItems }: { disabled?: boolean; onItems: (items: string[]) => void }) {
  const [phase, setPhase] = useState<Phase>("idle");
  const [error, setError] = useState<string | null>(null);
  const recorder = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<number | undefined>(undefined);

  const release = () => {
    window.clearTimeout(timer.current);
    stream.current?.getTracks().forEach((track) => track.stop());
    stream.current = null;
  };
  useEffect(() => release, []);

  async function send(blob: Blob) {
    setPhase("sending");
    try {
      const response = await fetch("/api/transcribe", { method: "POST", headers: { "Content-Type": blob.type || "audio/webm" }, body: blob });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(typeof body.detail === "string" ? body.detail : `Voice input failed (HTTP ${response.status}).`);
      const items = transcriptToItems(String(body.text ?? ""));
      if (items.length === 0) throw new Error("Could not hear any items. Try again, or type them.");
      onItems(items);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Voice input failed. You can keep typing.");
    } finally {
      setPhase("idle");
    }
  }

  async function start() {
    setError(null);
    if (typeof MediaRecorder === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      setError("This browser can't record audio. Please type your list.");
      return;
    }
    try {
      stream.current = await navigator.mediaDevices.getUserMedia({ audio: true });
    } catch {
      setError("Microphone access was blocked. Allow it in the browser, or type your list.");
      return;
    }
    const chunks: Blob[] = [];
    const rec = new MediaRecorder(stream.current);
    recorder.current = rec;
    rec.ondataavailable = (e) => e.data.size > 0 && chunks.push(e.data);
    rec.onstop = () => {
      release();
      if (chunks.length === 0) {
        setPhase("idle");
        setError("Nothing was recorded. Try again, or type your list.");
      } else {
        void send(new Blob(chunks, { type: rec.mimeType || "audio/webm" }));
      }
    };
    rec.start();
    setPhase("recording");
    timer.current = window.setTimeout(() => rec.state === "recording" && rec.stop(), MAX_SECONDS * 1000);
  }

  const stop = () => recorder.current?.state === "recording" && recorder.current.stop();
  const label = phase === "recording" ? "Stop recording" : phase === "sending" ? "Turning your voice into text" : "Speak your list";

  return (
    <span className="inline-flex items-center gap-2">
      <button
        type="button"
        onClick={phase === "recording" ? stop : start}
        disabled={disabled || phase === "sending"}
        aria-label={label}
        title={label}
        className={`inline-flex h-8 items-center gap-1.5 rounded-full border px-3 text-xs font-semibold transition disabled:opacity-50 ${
          phase === "recording" ? "border-f1 bg-f1/20 text-red-200" : "border-edge text-muted hover:border-white/40 hover:text-white"
        }`}
      >
        <span aria-hidden="true" className={phase === "recording" ? "pulse" : ""}>{phase === "recording" ? "●" : "🎙"}</span>
        {phase === "recording" ? "Stop" : phase === "sending" ? "Listening…" : "Speak"}
      </button>
      {error && (
        <span role="alert" className="text-xs text-red-300">
          {error}
        </span>
      )}
    </span>
  );
}
