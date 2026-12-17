import { useEffect, useState } from "react";
import type { SimClient, SimMediaUrl } from "../client";
import { clampButtons, clampRows, parsePayload } from "../payload";
import { mediaInfo } from "../media";
import type { ThreadMessage } from "../thread";
import type { SimMessage } from "../types";
import { MapView } from "./MapView";

export interface BubbleActions {
  onTap: (message: SimMessage, tapped: { id: string; title: string }) => void;
  onShareLocation: (message: SimMessage) => void;
}

export function formatDuration(s: number): string {
  const t = Math.max(0, Math.round(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

export function TextBubble({ text }: { text: string }) {
  return <p className="gm-text">{text}</p>;
}

export function ButtonsBubble({ message, body, buttons, onTap }: {
  message: SimMessage; body: string; buttons: { id: string; title: string }[]; onTap: BubbleActions["onTap"];
}) {
  return (
    <>
      <p className="gm-text">{body}</p>
      <div className="gm-buttons">
        {clampButtons(buttons).map((b) => (
          <button key={b.id} type="button" className="gm-btn" onClick={() => onTap(message, b)}>
            {b.title}
          </button>
        ))}
      </div>
    </>
  );
}

export function ListBubble({ message, body, button, rows, onTap }: {
  message: SimMessage; body: string; button: string; rows: { id: string; title: string; description?: string }[];
  onTap: BubbleActions["onTap"];
}) {
  const [open, setOpen] = useState(false);
  const shown = clampRows(rows);
  return (
    <>
      <p className="gm-text">{body}</p>
      <button type="button" className="gm-btn" aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        ☰ {button}
      </button>
      {open && (
        <ul className="gm-sheet" aria-label={button}>
          {shown.map((r) => (
            <li key={r.id}>
              <button type="button" className="gm-row" onClick={() => { setOpen(false); onTap(message, r); }}>
                <span className="gm-row-title">{r.title}</span>
                {r.description && <span className="gm-row-desc">{r.description}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

export function LocationRequestBubble({ message, body, onShare }: {
  message: SimMessage; body: string; onShare: BubbleActions["onShareLocation"];
}) {
  return (
    <>
      <p className="gm-text">{body}</p>
      <button type="button" className="gm-btn" onClick={() => onShare(message)}>📍 Send location</button>
    </>
  );
}

export function LocationBubble({ lat, lng, name }: { lat: number; lng: number; name?: string }) {
  return (
    <>
      <MapView marker={{ lat, lng }} height={110} label="Shared location" />
      <p className="gm-meta">{name ?? "Location"} · {lat.toFixed(4)}, {lng.toFixed(4)}</p>
    </>
  );
}

export function AudioBubble({ mediaKey, durationS, phoneId, client }: {
  mediaKey: string; durationS: number; phoneId?: string; client?: SimClient;
}) {
  const info = mediaInfo(mediaKey);
  const [dur, setDur] = useState(durationS);
  const [remote, setRemote] = useState<SimMediaUrl | null>();
  const [playbackFailed, setPlaybackFailed] = useState(false);
  const needsUrl = !info && Boolean(client && phoneId && mediaKey);
  useEffect(() => {
    if (!needsUrl || !client || !phoneId) return;
    let active = true;
    client.simMediaUrl(phoneId, mediaKey).then(
      (result) => { if (active) setRemote(result); },
      () => { if (active) setRemote(null); },
    );
    return () => { active = false; };
  }, [client, phoneId, mediaKey, needsUrl]);
  const url = info?.url ?? remote?.url;
  const loading = needsUrl && remote === undefined;
  return (
    <div className="gm-audio">
      {url && !playbackFailed ? (
        // eslint-disable-next-line jsx-a11y/media-has-caption -- voice notes have no caption track
        <audio
          controls
          src={url}
          preload="metadata"
          aria-label="Voice message"
          onError={() => {
            if (!info && remote && Date.parse(remote.expiresAt) <= Date.now() && client && phoneId) {
              setRemote(undefined);
              client.simMediaUrl(phoneId, mediaKey).then(setRemote, () => setRemote(null));
            } else {
              setPlaybackFailed(true);
            }
          }}
          onLoadedMetadata={(e) => {
            const d = e.currentTarget.duration;
            if (!dur && Number.isFinite(d)) setDur(d);
          }}
        />
      ) : (
        <span className="gm-meta">{loading ? "Loading audio…" : "Audio unavailable"}</span>
      )}
      <span className="gm-meta">🎤 {formatDuration(dur || info?.durationS || 0)}</span>
    </div>
  );
}

export function ImageBubble({ mediaKey }: { mediaKey: string }) {
  const info = mediaInfo(mediaKey);
  return info ? (
    <img className="gm-image" src={info.url} alt="Attachment from chat" />
  ) : (
    <span className="gm-meta">Image unavailable (not in this browser session)</span>
  );
}

export function MessageBubble({ message, actions, client }: {
  message: ThreadMessage; actions: BubbleActions; client?: SimClient;
}) {
  const p = parsePayload(message);
  let content;
  switch (p.kind) {
    case "text": content = <TextBubble text={p.text} />; break;
    case "interactive_buttons": content = <ButtonsBubble message={message} body={p.body} buttons={p.buttons} onTap={actions.onTap} />; break;
    case "interactive_list": content = <ListBubble message={message} body={p.body} button={p.button} rows={p.rows} onTap={actions.onTap} />; break;
    case "location_request": content = <LocationRequestBubble message={message} body={p.body} onShare={actions.onShareLocation} />; break;
    case "location": content = <LocationBubble lat={p.lat} lng={p.lng} name={p.name} />; break;
    case "audio": content = <AudioBubble key={JSON.stringify([message.phoneId, p.mediaKey])} mediaKey={p.mediaKey} durationS={p.durationS} phoneId={message.phoneId} client={client} />; break;
    case "image": content = <ImageBubble mediaKey={p.mediaKey} />; break;
    case "interactive": content = <TextBubble text={p.title} />; break;
    default: content = <p className="gm-meta">Unsupported message ({message.kind})</p>;
  }
  const time = new Date(message.at).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  return (
    <div className={`gm-bubble gm-${message.direction}${message.pending ? " gm-pending" : ""}`} data-kind={message.kind}>
      {content}
      <time className="gm-time" dateTime={message.at}>{time}</time>
      {message.pending && <span className="gm-meta"> · Sending…</span>}
      {message.failed && <span className="gm-error" role="alert"> · Not sent</span>}
    </div>
  );
}
