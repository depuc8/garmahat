import { useCallback, useEffect, useRef, useState } from "react";
import { SimClient } from "../client";
import { buildTapInput, newRequestId } from "../payload";
import type { SimMessage, SimPhone, SimSendInput } from "../types";
import { MessageBubble } from "./Bubbles";
import { Composer } from "./Composer";
import { LocationPicker } from "./LocationPicker";

export function useThread(client: SimClient, phoneId: string) {
  const [messages, setMessages] = useState<SimMessage[]>([]);
  const add = useCallback((m: SimMessage) => {
    setMessages((prev) => (prev.some((x) => x.id === m.id) ? prev : [...prev, m]));
  }, []);
  useEffect(() => {
    let live = true;
    client.simThread(phoneId).then((t) => { if (live) setMessages((prev) => {
      const seen = new Set(t.map((m) => m.id));
      return [...t, ...prev.filter((m) => !seen.has(m.id))];
    }); }).catch(() => {});
    const off = client.onSimMessage(phoneId, (m) => { if (live) add(m); });
    return () => { live = false; off(); };
  }, [client, phoneId, add]);
  return { messages, add };
}

export function PhoneSim({ client, phone, fullScreen = false }: {
  client: SimClient; phone: SimPhone; fullScreen?: boolean;
}) {
  const { messages, add } = useThread(client, phone.id);
  const [picking, setPicking] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [messages.length]);

  const send = useCallback(async (input: SimSendInput) => {
    setError(null);
    try { add(await client.simSend(input)); }
    catch (e) { setError(e instanceof Error ? e.message : "Send failed"); }
  }, [client, add]);

  const base = { phoneId: phone.id };
  const sendMedia = async (kind: "audio" | "image", file: Blob, durationS?: number) => {
    try {
      const mediaKey = await client.uploadMedia(phone.id, kind, file, durationS);
      await send({ ...base, kind, mediaKey, mimeType: file.type, clientRequestId: newRequestId() });
    } catch (e) { setError(e instanceof Error ? e.message : "Upload failed"); }
  };

  return (
    <section className={`gm-phone${fullScreen ? " gm-phone-full" : ""}`} aria-label={`Simulated phone: ${phone.label}`}>
      <header className="gm-phone-head">
        <div>
          <h2>{phone.label}</h2>
          <span className="gm-meta">{phone.number} · Simulated phone</span>
        </div>
        <span className={`gm-chip gm-chip-${phone.role}`}>{phone.role}</span>
      </header>
      <div className="gm-chat" role="log" aria-live="polite" aria-label={`Chat with ${phone.label}`}>
        {messages.length === 0 && <p className="gm-empty">No messages yet. Say hello.</p>}
        {messages.map((m) => (
          <MessageBubble key={m.id} message={m} actions={{
            onTap: (msg, tapped) => void send(buildTapInput(phone.id, msg.id, tapped)),
            onShareLocation: () => setPicking(true),
          }} />
        ))}
        <div ref={end} />
      </div>
      {error && <p className="gm-error" role="alert">{error}</p>}
      {picking && (
        <LocationPicker onCancel={() => setPicking(false)} onSend={(p) => {
          setPicking(false);
          void send({ ...base, kind: "location", location: p, locationName: "Dropped pin", clientRequestId: newRequestId() });
        }} />
      )}
      <Composer
        onText={(text) => void send({ ...base, kind: "text", text, clientRequestId: newRequestId() })}
        onPickLocation={() => setPicking(true)}
        onAudioFile={(f, d) => void sendMedia("audio", f, d)}
        onImageFile={(f) => void sendMedia("image", f)}
      />
    </section>
  );
}

export function SimBanner() {
  return (
    <div className="gm-banner" role="note">
      Simulated phones. Messages enter the same AWS pipeline as WhatsApp (End User Messaging Social event format → SNS → SQS → Lambda).
    </div>
  );
}
