import { Fragment, useCallback, useEffect, useReducer, useRef, useState } from "react";
import { SimClient } from "../client";
import { buildTapInput, newRequestId } from "../payload";
import { collapseRepeats } from "../collapse";
import { optimisticMessage, threadReducer, type ThreadMessage } from "../thread";
import type { SimPhone, SimSendInput } from "../types";
import { MessageBubble } from "./Bubbles";
import { Composer } from "./Composer";
import { LocationPicker } from "./LocationPicker";

const phoneTheme: Record<string, string> = { reporter: "gm-block-orange", volunteer: "gm-block-purple", shelter: "gm-block-green" };

export function useThread(client: SimClient, phoneId: string) {
  const [messages, dispatch] = useReducer(threadReducer, [] as ThreadMessage[]);
  useEffect(() => {
    let live = true;
    const refetch = () => {
      client.simThread(phoneId).then((t) => { if (live) dispatch({ type: "load", messages: t }); }).catch(() => {});
    };
    refetch();
    const off = client.onSimMessage(phoneId, (m) => { if (live) dispatch({ type: "receive", message: m }); }, { onReconnect: refetch });
    return () => { live = false; off(); };
  }, [client, phoneId]);
  return { messages, dispatch };
}

export function PhoneSim({ client, phone, fullScreen = false }: {
  client: SimClient; phone: SimPhone; fullScreen?: boolean;
}) {
  const { messages, dispatch } = useThread(client, phone.id);
  const [picking, setPicking] = useState(false);
  const [openRefs, setOpenRefs] = useState<Set<string>>(new Set());
  // Volunteers get one request per dispatch round; show only the latest per case unless expanded.
  const { hidden, earlier } = phone.role.toLowerCase() === "volunteer" ? collapseRepeats(messages) : { hidden: new Set<string>(), earlier: new Map<string, { ref: string; ids: string[] }>() };
  const refOf = new Map<string, string>();
  earlier.forEach(({ ref, ids }) => ids.forEach((id) => refOf.set(id, ref)));
  const toggle = (ref: string) => setOpenRefs((s) => { const n = new Set(s); if (n.has(ref)) n.delete(ref); else n.add(ref); return n; });
  const [error, setError] = useState<string | null>(null);
  const chat = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (chat.current) chat.current.scrollTop = chat.current.scrollHeight;
  }, [messages.length]);

  const send = useCallback(async (input: SimSendInput) => {
    setError(null);
    const clientRequestId = input.clientRequestId ?? newRequestId();
    const withId = { ...input, clientRequestId };
    dispatch({ type: "optimistic", message: optimisticMessage(withId) });
    try {
      dispatch({ type: "confirm", clientRequestId, message: await client.simSend(withId) });
    } catch (e) {
      dispatch({ type: "fail", clientRequestId });
      setError(e instanceof Error ? e.message : "Send failed");
    }
  }, [client, dispatch]);

  const base = { phoneId: phone.id };
  const sendMedia = async (kind: "audio" | "image", file: Blob, durationS?: number) => {
    try {
      const mediaKey = await client.uploadMedia(phone.id, kind, file, durationS);
      await send({ ...base, kind, mediaKey, mimeType: file.type, clientRequestId: newRequestId() });
    } catch (e) { setError(e instanceof Error ? e.message : "Upload failed"); }
  };

  return (
    <section className={`gm-phone${fullScreen ? " gm-phone-full" : ""}`} aria-label={`Simulated phone: ${phone.label}`}>
      <header className={`gm-phone-head gm-block ${phoneTheme[phone.role.toLowerCase()] ?? "gm-block-green"}`}>
        <div>
          <h2>{phone.label}</h2>
          <span className="gm-meta">{phone.number}<br />Simulated phone</span>
        </div>
        <span className={`gm-chip gm-chip-${phone.role}`}>{phone.role}</span>
      </header>
      <div ref={chat} className="gm-chat" role="log" aria-live="polite" aria-label={`Chat with ${phone.label}`}>
        {messages.length === 0 && <p className="gm-empty">No messages yet. Say hello.</p>}
        {messages.map((m) => {
          if (hidden.has(m.id) && !openRefs.has(refOf.get(m.id) ?? "")) return null;
          const group = earlier.get(m.id);
          return (
            <Fragment key={m.id}>
              {group && (
                <button type="button" className="gm-earlier" aria-expanded={openRefs.has(group.ref)} onClick={() => toggle(group.ref)}>
                  {openRefs.has(group.ref) ? `Hide earlier requests for ${group.ref}` : `${group.ids.length} earlier request${group.ids.length > 1 ? "s" : ""} for ${group.ref}`}
                </button>
              )}
              <MessageBubble message={m} client={client} actions={{
                onTap: (msg, tapped) => void send(buildTapInput(phone.id, msg.id, tapped)),
                onShareLocation: () => setPicking(true),
              }} />
            </Fragment>
          );
        })}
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
    <details className="gm-simnote" role="note">
      <summary>Simulated phones <span aria-hidden="true">ⓘ</span></summary>
      <p>Messages enter the same AWS pipeline as WhatsApp: End User Messaging Social event format → SNS → SQS → Lambda.</p>
    </details>
  );
}
