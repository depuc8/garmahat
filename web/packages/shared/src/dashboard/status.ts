import type { SystemStatus } from "./types";

/** The triage model is a stub when its id starts with "stub" (e.g. "stub-llm/1.0"). */
export const isStubModel = (modelId: string | null | undefined): boolean => (modelId ?? "").toLowerCase().startsWith("stub");

export interface StatusChip { id: "simulated-phones" | "ai-stub"; text: string }

export function statusChips(status: SystemStatus | null): StatusChip[] {
  if (!status) return [];
  const chips: StatusChip[] = [];
  if (status.testingMode || status.whatsappChannel.toUpperCase().includes("SIM")) chips.push({ id: "simulated-phones", text: "Simulated phones" });
  if (isStubModel(status.modelId)) chips.push({ id: "ai-stub", text: "AI triage: stub (Bedrock access pending)" });
  return chips;
}

/** Banner text when any timer is scaled (scale other than 1), e.g. "Timers ×10". Null when real-time. */
export function timersLabel(scale: number | null | undefined): string | null {
  if (scale === null || scale === undefined || !Number.isFinite(scale) || scale <= 0 || scale === 1) return null;
  return `Timers ×${Number(scale.toPrecision(3))}`;
}
