import type { CreateReportRequest, CreateReportResponse, StatusResponse } from "./types";

export class ApiError extends Error {
  constructor(readonly status: number) { super(`Report API ${status}`); }
}

/** Typed client for §4.6. `baseUrl` comes from VITE_REPORT_API_URL (empty in mock mode: MSW answers same-origin). */
export class ReportApi {
  constructor(private readonly baseUrl: string, private readonly fetchImpl: typeof fetch = (...a) => fetch(...a)) {}

  private async call(path: string, init?: RequestInit): Promise<Response> {
    const res = await this.fetchImpl(`${this.baseUrl.replace(/\/$/, "")}${path}`, {
      ...init, headers: { "content-type": "application/json", ...init?.headers },
    });
    if (!res.ok) throw new ApiError(res.status);
    return res;
  }
  async createReport(body: CreateReportRequest): Promise<CreateReportResponse> {
    return (await this.call("/v1/reports", { method: "POST", body: JSON.stringify(body) })).json() as Promise<CreateReportResponse>;
  }
  async getStatus(token: string): Promise<StatusResponse> {
    return (await this.call(`/v1/reports/${encodeURIComponent(token)}`)).json() as Promise<StatusResponse>;
  }
  async answer(token: string, question: string, answer: string): Promise<void> {
    await this.call(`/v1/reports/${encodeURIComponent(token)}/answers`, { method: "POST", body: JSON.stringify({ question, answer }) });
  }
  /** `false` when the 10-minute window has passed (409). */
  async cancel(token: string): Promise<boolean> {
    try { await this.call(`/v1/reports/${encodeURIComponent(token)}/cancel`, { method: "POST" }); return true; }
    catch (e) { if (e instanceof ApiError && e.status === 409) return false; throw e; }
  }
}
