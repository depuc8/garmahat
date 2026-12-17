import type { CreateReportRequest, CreateReportResponse, StatusResponse } from "../types";

interface Rec { caseRef: string; polls: number; answered: boolean; cancelled: boolean; createdAt: number }
let reports = new Map<string, Rec>();
let byRequest = new Map<string, CreateReportResponse>();
let seq = 0;
export const CANCEL_WINDOW_MS = 10 * 60_000;
export const MOCK_QUESTION = "Is the person awake and answering you?";
export const resetMock = () => { reports = new Map(); byRequest = new Map(); seq = 0; };

/** Fake number from the reserved test range, never a real one. */
const TEST_WA = "https://wa.me/910000000001";

export function createReport(req: CreateReportRequest, now = Date.now()): CreateReportResponse {
  const prior = byRequest.get(req.clientRequestId);
  if (prior) return prior; // idempotent retry
  const caseRef = `GM-${4821 + seq++}`;
  const statusToken = `mock-token-${seq.toString().padStart(4, "0")}-${"0".repeat(20)}`;
  reports.set(statusToken, { caseRef, polls: 0, answered: false, cancelled: false, createdAt: now });
  const res = { caseRef, statusToken, whatsappLink: `${TEST_WA}?text=${encodeURIComponent(`${caseRef} ${statusToken}`)}` };
  byRequest.set(req.clientRequestId, res);
  return res;
}

/** Each poll moves the demo one step: question first, then dispatching, on the way, there, done. */
export function getStatus(token: string): StatusResponse | null {
  const r = reports.get(token);
  if (!r) return null;
  if (r.cancelled) return { caseRef: r.caseRef, stateLabel: "CANCELLED" };
  r.polls++;
  if (!r.answered) return { caseRef: r.caseRef, stateLabel: "NEEDS_INFO", question: MOCK_QUESTION };
  const step = r.polls;
  if (step <= 2) return { caseRef: r.caseRef, stateLabel: "DISPATCHING" };
  if (step <= 3) return { caseRef: r.caseRef, stateLabel: "ASSIGNED", etaMinutes: 8 };
  if (step <= 4) return { caseRef: r.caseRef, stateLabel: "ON_SITE" };
  return { caseRef: r.caseRef, stateLabel: "RESOLVED", outcomeText: "A volunteer gave a blanket and stayed until help arrived. (Demo text)" };
}

export function answer(token: string): boolean {
  const r = reports.get(token);
  if (!r) return false;
  r.answered = true;
  r.polls = 0;
  return true;
}

export function cancel(token: string, now = Date.now()): "ok" | "late" | "missing" {
  const r = reports.get(token);
  if (!r) return "missing";
  if (now - r.createdAt > CANCEL_WINDOW_MS) return "late";
  r.cancelled = true;
  return "ok";
}
