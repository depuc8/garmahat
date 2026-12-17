import { http, HttpResponse } from "msw";
import type { CreateReportRequest } from "../types";
import { MAX_REQUEST_ID, MAX_TEXT, validateForm } from "../validation";
import { answer, cancel, createReport, getStatus } from "./store";

/** Mirrors the API Gateway request validation: a bad body is a 400, an unknown token a 404. */
export const handlers = [
  http.post("*/v1/reports", async ({ request }) => {
    const b = (await request.json().catch(() => null)) as Partial<CreateReportRequest> | null;
    const loc = b?.location;
    const idOk = typeof b?.clientRequestId === "string" && b.clientRequestId.length >= 1 && b.clientRequestId.length <= MAX_REQUEST_ID;
    const bad = !b || !idOk || !loc || loc.source !== "map_pin" || typeof loc.accuracyM !== "number"
      || (b.text !== undefined && (typeof b.text !== "string" || b.text.length > MAX_TEXT))
      || Object.keys(validateForm({ pin: loc, text: "", consent: false, phone: "" })).length > 0;
    if (bad) return HttpResponse.json({ message: "invalid request" }, { status: 400 });
    return HttpResponse.json(createReport(b as CreateReportRequest), { status: 201 });
  }),
  http.get("*/v1/reports/:token", ({ params }) => {
    const s = getStatus(String(params.token));
    return s ? HttpResponse.json(s) : HttpResponse.json({ message: "not found" }, { status: 404 });
  }),
  http.post("*/v1/reports/:token/answers", ({ params }) =>
    answer(String(params.token)) ? new HttpResponse(null, { status: 204 }) : HttpResponse.json({ message: "not found" }, { status: 404 })),
  http.post("*/v1/reports/:token/cancel", ({ params }) => {
    const r = cancel(String(params.token));
    if (r === "ok") return new HttpResponse(null, { status: 204 });
    return HttpResponse.json({ message: r === "late" ? "too late" : "not found" }, { status: r === "late" ? 409 : 404 });
  }),
];
