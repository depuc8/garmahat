import { setupWorker } from "msw/browser";
import { handlers, liveModeHandlers } from "./handlers";
import { liveConfig } from "../client";

export const worker = setupWorker(...(liveConfig ? liveModeHandlers : handlers));
