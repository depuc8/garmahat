import { useEffect, useRef, useState } from "react";
import QRCode from "qrcode";
import type { Volunteer, VolunteerLink } from "@garmahat/shared";
import { dashClient } from "../client";

/** Modal showing a one-time sign-in link as text, QR code and Copy. The URL is never logged. */
export function IssueLinkDialog({ volunteerName, link, onClose }: { volunteerName: string; link: VolunteerLink; onClose: () => void }) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [copied, setCopied] = useState(false);
  const [copyFailed, setCopyFailed] = useState(false);
  useEffect(() => {
    if (canvas.current) void QRCode.toCanvas(canvas.current, link.url, { width: 220, margin: 1 }).catch(() => {});
  }, [link.url]);
  const copy = () => {
    navigator.clipboard.writeText(link.url).then(() => { setCopied(true); setCopyFailed(false); }, () => setCopyFailed(true));
  };
  return (
    <div className="gm-dialog-back">
      <div className="gm-dialog" role="dialog" aria-modal="true" aria-label={`Sign-in link for ${volunteerName}`}>
        <h2>Sign-in link for {volunteerName}</h2>
        <canvas ref={canvas} role="img" aria-label="QR code of the sign-in link" />
        <output className="gm-dialog-url">{link.url}</output>
        <p className="gm-meta">Single use · expires in 15 min</p>
        <div className="gm-buttons">
          <button type="button" className="gm-btn gm-primary" onClick={copy}>{copied ? "Copied" : "Copy"}</button>
          <button type="button" className="gm-btn" onClick={onClose}>Close</button>
        </div>
        {copyFailed && <p className="gm-error" role="alert">Could not copy. Select the link above instead.</p>}
      </div>
    </div>
  );
}

export function IssueLinkButton({ volunteer }: { volunteer: Volunteer }) {
  const [link, setLink] = useState<VolunteerLink | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const issue = () => {
    setBusy(true); setError(null);
    dashClient.issueVolunteerLink(volunteer.id).then(setLink, (e: unknown) => setError(e instanceof Error ? e.message : "Could not issue a link"))
      .finally(() => setBusy(false));
  };
  return (
    <>
      <button type="button" className="gm-btn" disabled={busy} aria-label={`Issue link for ${volunteer.name}`} onClick={issue}>Issue link</button>
      {error && <span className="gm-error" role="alert">{error}</span>}
      {link && <IssueLinkDialog volunteerName={volunteer.name} link={link} onClose={() => setLink(null)} />}
    </>
  );
}
