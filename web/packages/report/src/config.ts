import { ReportApi } from "./api";

const env = import.meta.env as Record<string, string | undefined>;
/** Mock unless VITE_REPORT_API_URL is set; VITE_REPORT_MOCK=1 keeps mocks even then. */
export const mocked = !env.VITE_REPORT_API_URL || env.VITE_REPORT_MOCK === "1";
export const api = new ReportApi(mocked ? "" : env.VITE_REPORT_API_URL!);
/** Where "message us instead" goes (a wa.me link). Unset: a placeholder is shown. */
export const MESSAGE_US_URL = env.VITE_MESSAGE_US_URL ?? "";
