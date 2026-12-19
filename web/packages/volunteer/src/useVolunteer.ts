import { useCallback, useEffect, useReducer, useRef, useState } from "react";
import type { VolunteerClient } from "./client";
import { offersReducer } from "./offers";
import type { GeoPoint, ItemQty, OutcomeCode, PassReason, PositionSource, TravelMode, VolunteerSelf } from "./types";

export function useVolunteer(client: VolunteerClient, subscribe?: (cb: () => void) => () => void) {
  const [me, setMe] = useState<VolunteerSelf | null>(null);
  const [offers, dispatch] = useReducer(offersReducer, []);
  const [error, setError] = useState<string | null>(null);
  const [doneRef, setDoneRef] = useState<string | null>(null);
  const requestIds = useRef(new Map<string, string>());

  // A mutation can answer with no body (setDuty returns null on the stage); keep the last view and let refresh() fill it.
  const apply = useCallback((self: VolunteerSelf | null | undefined) => {
    if (!self) return;
    setMe(self); dispatch({ type: "sync", offers: self.pendingOffers ?? [] });
  }, []);
  const refresh = useCallback(async () => {
    try { apply(await client.me()); setError(null); } catch (e) { setError((e as Error).message); }
  }, [client, apply]);

  useEffect(() => {
    void Promise.resolve().then(refresh);
    const poll = setInterval(() => void refresh(), 10_000);
    const tick = setInterval(() => dispatch({ type: "tick", now: Date.now() }), 1000);
    const unsub = subscribe?.(() => void refresh());
    return () => { clearInterval(poll); clearInterval(tick); unsub?.(); };
  }, [refresh, subscribe]);

  const run = useCallback(async (f: () => Promise<unknown>) => {
    try { await f(); setError(null); await refresh(); } catch (e) { setError((e as Error).message); }
  }, [refresh]);

  return {
    me, offers, error, doneRef,
    setDuty: (on: boolean, position?: GeoPoint, travel?: TravelMode) => run(async () => apply(await client.setDuty(on, position, travel))),
    updatePosition: (p: GeoPoint, source: PositionSource, accuracyM?: number) => run(() => client.updatePosition(p, source, accuracyM)),
    respond: async (offerId: string, accept: boolean, passReason?: PassReason) => {
      // One id per offer: a retry after a network failure is the same request, not a second answer.
      const clientRequestId = requestIds.current.get(offerId) ?? crypto.randomUUID();
      requestIds.current.set(offerId, clientRequestId);
      dispatch({ type: "sending", offerId });
      try {
        const r = await client.respondToOffer(offerId, accept, clientRequestId, accept ? undefined : passReason);
        dispatch({ type: "result", offerId, accept, outcome: r.outcome });
        await refresh();
      } catch { dispatch({ type: "failed", offerId }); }
    },
    dismiss: (offerId: string) => dispatch({ type: "dismiss", offerId }),
    markReached: (caseId: string) => run(() => client.markReached(caseId)),
    recordOutcome: (caseId: string, ref: string, codes: OutcomeCode[], extra: { itemsGiven?: ItemQty[]; shelterId?: string; note?: string }) =>
      run(async () => { await client.recordOutcome(caseId, codes, extra); setDoneRef(ref); }),
    release: (caseId: string) => run(() => client.releaseCase(caseId)),
    clearDone: () => setDoneRef(null),
  };
}
