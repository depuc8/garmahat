import { useRef, useState } from "react";

export interface ComposerProps {
  disabled?: boolean;
  onText: (text: string) => void;
  onPickLocation: () => void;
  onAudioFile: (file: Blob, durationS?: number) => void;
  onImageFile: (file: File) => void;
}

function audioDuration(file: Blob): Promise<number | undefined> {
  return new Promise((resolve) => {
    const a = document.createElement("audio");
    const url = URL.createObjectURL(file);
    a.preload = "metadata";
    a.onloadedmetadata = () => { URL.revokeObjectURL(url); resolve(Number.isFinite(a.duration) ? a.duration : undefined); };
    a.onerror = () => { URL.revokeObjectURL(url); resolve(undefined); };
    a.src = url;
  });
}

export function Composer({ disabled, onText, onPickLocation, onAudioFile, onImageFile }: ComposerProps) {
  const [text, setText] = useState("");
  const [recording, setRecording] = useState(false);
  const rec = useRef<{ r: MediaRecorder; started: number } | null>(null);
  const audioIn = useRef<HTMLInputElement>(null);
  const imageIn = useRef<HTMLInputElement>(null);
  const canRecord = typeof MediaRecorder !== "undefined" && !!navigator.mediaDevices?.getUserMedia;

  async function toggleRecord() {
    if (rec.current) { rec.current.r.stop(); return; }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const r = new MediaRecorder(stream);
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => chunks.push(e.data);
      r.onstop = () => {
        stream.getTracks().forEach((t) => t.stop());
        const started = rec.current?.started ?? Date.now();
        rec.current = null;
        setRecording(false);
        onAudioFile(new Blob(chunks, { type: r.mimeType || "audio/webm" }), (Date.now() - started) / 1000);
      };
      rec.current = { r, started: Date.now() };
      r.start();
      setRecording(true);
    } catch {
      setRecording(false);
    }
  }

  function submit(e: React.FormEvent) {
    e.preventDefault();
    const t = text.trim();
    if (!t) return;
    onText(t);
    setText("");
  }

  return (
    <form className="gm-composer" onSubmit={submit}>
      <button type="button" className="gm-icon" aria-label="Share location" disabled={disabled} onClick={onPickLocation}>📍</button>
      <button type="button" className="gm-icon" aria-label="Upload photo" disabled={disabled} onClick={() => imageIn.current?.click()}>🖼️</button>
      <button type="button" className="gm-icon" aria-label="Upload audio file" disabled={disabled} onClick={() => audioIn.current?.click()}>🎵</button>
      {canRecord && (
        <button type="button" className={`gm-icon${recording ? " gm-rec" : ""}`} aria-pressed={recording}
          aria-label={recording ? "Stop recording" : "Record voice message"} disabled={disabled} onClick={() => void toggleRecord()}>
          {recording ? "⏹" : "🎤"}
        </button>
      )}
      <input className="gm-input" aria-label="Message" placeholder="Message" value={text} disabled={disabled}
        onChange={(e) => setText(e.target.value)} />
      <button type="submit" className="gm-btn gm-primary" disabled={disabled || !text.trim()}>Send</button>
      <input ref={audioIn} type="file" accept="audio/*" hidden aria-hidden="true" tabIndex={-1}
        onChange={async (e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onAudioFile(f, await audioDuration(f)); }} />
      <input ref={imageIn} type="file" accept="image/*" hidden aria-hidden="true" tabIndex={-1}
        onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onImageFile(f); }} />
    </form>
  );
}
