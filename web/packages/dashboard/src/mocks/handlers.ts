import { http, HttpResponse } from "msw";
import { graphql } from "msw/graphql";
import { mediaInfo, type Case, type SimMessage, type SimSendInput } from "@garmahat/shared";
import { SIM_PHONES } from "./data";
import { CITY_ID, SHELTERS, SYSTEM_STATUS, summarize } from "./dashData";
import { allCases, allVolunteers, findCase, isOpen, transition } from "./dashStore";
import { append, nextId, publish, thread } from "./store";

export const REPLY_DELAY_MS = 800;

function inboundPayload(i: SimSendInput): object {
  switch (i.kind) {
    case "text": return { text: i.text ?? "" };
    case "interactive": return { id: i.interactiveId ?? "", title: i.interactiveTitle ?? "" };
    case "location": return { lat: i.location?.lat ?? 0, lng: i.location?.lng ?? 0, name: i.locationName ?? "" };
    case "audio": return { mediaKey: i.mediaKey ?? "", durationS: Math.round(mediaInfo(i.mediaKey ?? "")?.durationS ?? 0) };
    case "image": return { mediaKey: i.mediaKey ?? "" };
    default: return {};
  }
}

const msg = (phoneId: string, direction: "in" | "out", kind: string, payload: object): SimMessage => ({
  phoneId, id: nextId(), direction, kind, payload: JSON.stringify(payload), at: new Date().toISOString(),
});

/** Scripted outbound reply: ack text, reply buttons, location request (plus a list if asked). */
export function scriptReply(phoneId: string, input: SimSendInput, delay = REPLY_DELAY_MS): void {
  const caseId = "01MOCKCASE0000000000000000";
  const steps: SimMessage[] = [
    msg(phoneId, "out", "text", { text: "Got it. Your message was received by the simulated pipeline (AI: stub)." }),
    msg(phoneId, "out", "interactive_buttons", {
      body: "Is the person responsive?",
      buttons: [
        { id: `F|R|${caseId}|RESP|Y`, title: "Yes" },
        { id: `F|R|${caseId}|RESP|N`, title: "No" },
        { id: `F|R|${caseId}|RESP|U`, title: "Not sure" },
      ],
    }),
    msg(phoneId, "out", "location_request", { body: "Please share the location of the person." }),
  ];
  if (input.kind === "text" && /list/i.test(input.text ?? "")) {
    steps.push(msg(phoneId, "out", "interactive_list", {
      body: "What do they need most?", button: "Choose need",
      rows: ["Blanket", "Warm clothes", "Food", "Hot drink", "Shelter bed", "Medical help"].map((t, i) => ({
        id: `N|R|${caseId}|${i}`, title: t, description: `Request: ${t.toLowerCase()}`,
      })),
    }));
  }
  steps.forEach((m, i) => setTimeout(() => publish(m), delay + i * 600));
}

type GqlLink = ReturnType<typeof graphql.link>;

function simHandlers(gql: GqlLink) {
  return [
  gql.query("SimPhones", () => HttpResponse.json({ data: { simPhones: SIM_PHONES } })),
  gql.query("SimThread", ({ variables }) => {
    const { phoneId, limit } = variables as { phoneId: string; limit?: number };
    return HttpResponse.json({ data: { simThread: thread(phoneId).slice(-(limit ?? 100)) } });
  }),
  gql.mutation("SimSend", ({ variables }) => {
    const { input } = variables as { input: SimSendInput };
    const echoed = msg(input.phoneId, "in", input.kind, inboundPayload(input));
    append(echoed);
    scriptReply(input.phoneId, input);
    return HttpResponse.json({ data: { simSend: echoed } });
  }),
  gql.mutation("SimUploadUrl", ({ variables }) => {
    const { phoneId, kind } = variables as { phoneId: string; kind: string };
    const key = `sim/${phoneId}/${kind}-${nextId()}`;
    // AWSJSON scalar: a JSON-encoded string, as the real resolver returns.
    return HttpResponse.json({ data: { simUploadUrl: JSON.stringify({ url: `https://sim-media.invalid/${key}`, key }) } });
  }),
  ];
}

function dashHandlers(gql: GqlLink) {
  return [
  gql.query("OpenCases", () => HttpResponse.json({ data: { openCases: allCases().filter(isOpen).map(summarize) } })),
  gql.query("MapSnapshot", () => HttpResponse.json({
    data: {
      mapSnapshot: {
        cases: allCases().filter(isOpen).map(summarize), volunteers: allVolunteers(), shelters: SHELTERS,
        collectionPoints: [], hotspots: [], surge: { active: false, since: null, trigger: null, forecastMinC: null },
      },
    },
  })),
  gql.query("CaseDetail", ({ variables }) => {
    const { id, shortRef } = variables as { id?: string; shortRef?: string };
    return HttpResponse.json({ data: { case: findCase(id, shortRef) ?? null } });
  }),
  gql.query("Volunteers", ({ variables }) => {
    const { cityId, onDutyOnly } = variables as { cityId: string; onDutyOnly?: boolean };
    const volunteers = cityId === CITY_ID ? allVolunteers().filter((v) => !onDutyOnly || v.onDuty) : [];
    return HttpResponse.json({ data: { volunteers } });
  }),
  gql.mutation("IssueVolunteerLink", ({ variables }) => {
    const { volunteerId } = variables as { volunteerId: string };
    return HttpResponse.json({ data: { issueVolunteerLink: {
      volunteerId, url: `https://demo.invalid/v/#u=${volunteerId}&t=demo-token`, expiresAt: new Date(Date.now() + 15 * 60_000).toISOString(),
    } } });
  }),
  gql.mutation("AssignCase", ({ variables }) => {
    const { caseId, volunteerId, reason } = variables as { caseId: string; volunteerId: string; reason: string };
    const c = findCase(caseId);
    if (!c) return HttpResponse.json({ errors: [{ message: "Not found" }] });
    if (c.assignment) return HttpResponse.json({ errors: [{ message: "Case already assigned" }] });
    if (c.state !== "DISPATCHING" && c.state !== "ESCALATED") {
      return HttpResponse.json({ errors: [{ message: "Case not open for assignment" }] });
    }
    const v = allVolunteers().find((x) => x.id === volunteerId);
    if (!v?.onDuty || v.status === "BUSY" || v.status === "OFF_DUTY") {
      return HttpResponse.json({ errors: [{ message: "Volunteer not available" }] });
    }
    transition(caseId, "ASSIGNED", v.name, reason);
    return HttpResponse.json({ data: { assignCase: c } });
  }),
  gql.mutation("SetUrgency", ({ variables }) => {
    const { caseId, level, reason } = variables as { caseId: string; level: Case["urgencyLevel"]; reason: string };
    const c = findCase(caseId);
    if (c) {
      c.urgencyLevel = level;
      c.timeline.items.push({ at: new Date().toISOString(), actor: "coordinator", action: `Urgency set to ${level}`, fromState: null, toState: null, reason, details: null });
    }
    return HttpResponse.json({ data: { setUrgency: c ?? null } });
  }),
  gql.mutation("AddCaseNote", ({ variables }) => {
    const { caseId, note } = variables as { caseId: string; note: string };
    const e = { at: new Date().toISOString(), actor: "coordinator", action: "Note", fromState: null, toState: null, reason: note, details: null };
    findCase(caseId)?.timeline.items.push(e);
    return HttpResponse.json({ data: { addCaseNote: e } });
  }),
  gql.mutation("PromptBeds", () => HttpResponse.json({ data: { promptBeds: true } })),
  gql.query("Shelters", () => HttpResponse.json({ data: { shelters: SHELTERS } })),
  gql.query("SystemStatus", () => HttpResponse.json({ data: { systemStatus: SYSTEM_STATUS } })),
  ];
}

export const handlers = [
  ...simHandlers(graphql.link("*/graphql")),
  ...dashHandlers(graphql.link("*/graphql")),
  http.put("https://sim-media.invalid/*", () => new HttpResponse(null, { status: 200 })),
];

/** Live mode: only same-origin /graphql is mocked (dashboard pages). AppSync and S3 are never intercepted. */
export const liveModeHandlers = dashHandlers(graphql.link("/graphql"));
