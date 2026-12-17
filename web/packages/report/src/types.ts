// Shapes of the public report API, PLAN §4.6.
export interface ReportLocation { lat: number; lng: number; accuracyM: number; source: "map_pin" }
export interface CreateReportRequest {
  location: ReportLocation; text?: string; phone?: string; language?: string; clientRequestId: string;
}
export interface CreateReportResponse { caseRef: string; statusToken: string; whatsappLink: string }
export interface StatusResponse { caseRef: string; stateLabel: string; etaMinutes?: number; outcomeText?: string; question?: string }
