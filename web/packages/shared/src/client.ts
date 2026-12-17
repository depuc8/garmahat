import { registerMedia } from "./media";
import type { MediaKind, SimMessage, SimPhone, SimSendInput, SimUploadUrl } from "./types";

export const SIM_PHONES_QUERY = /* GraphQL */ `
  query SimPhones { simPhones { id label role number language } }
`;
export const SIM_THREAD_QUERY = /* GraphQL */ `
  query SimThread($phoneId: ID!, $limit: Int) {
    simThread(phoneId: $phoneId, limit: $limit) { phoneId id direction kind payload at }
  }
`;
export const SIM_SEND_MUTATION = /* GraphQL */ `
  mutation SimSend($input: SimSendInput!) { simSend(input: $input) { phoneId id direction kind payload at } }
`;
export const SIM_UPLOAD_URL_MUTATION = /* GraphQL */ `
  mutation SimUploadUrl($phoneId: ID!, $kind: String!, $contentType: String!) {
    simUploadUrl(phoneId: $phoneId, kind: $kind, contentType: $contentType) { url key }
  }
`;
export const ON_SIM_MESSAGE_SUBSCRIPTION = /* GraphQL */ `
  subscription OnSimMessage($phoneId: ID!) { onSimMessage(phoneId: $phoneId) { phoneId id direction kind payload at } }
`;

/** Subscription transport. Real one (AppSync websocket) is wired in T09; mocks install their own. */
export type SubscribeFn = (phoneId: string, onMessage: (m: SimMessage) => void) => () => void;

export interface SimClientOptions {
  endpoint?: string;
  fetchImpl?: typeof fetch;
  subscribe?: SubscribeFn;
}

interface GqlResponse<T> { data?: T; errors?: { message: string }[] }

export class SimClient {
  private readonly endpoint: string;
  private readonly fetchImpl: typeof fetch;
  private subscribeFn: SubscribeFn | undefined;

  constructor(opts: SimClientOptions = {}) {
    this.endpoint = opts.endpoint ?? "/graphql";
    this.fetchImpl = opts.fetchImpl ?? ((...a) => fetch(...a));
    this.subscribeFn = opts.subscribe;
  }

  setSubscribe(fn: SubscribeFn): void {
    this.subscribeFn = fn;
  }

  private async request<T>(query: string, variables: Record<string, unknown>): Promise<T> {
    const res = await this.fetchImpl(this.endpoint, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ query, variables }),
    });
    if (!res.ok) throw new Error(`GraphQL HTTP ${res.status}`);
    const body = (await res.json()) as GqlResponse<T>;
    if (body.errors?.length || !body.data) throw new Error(body.errors?.[0]?.message ?? "GraphQL: no data");
    return body.data;
  }

  async simPhones(): Promise<SimPhone[]> {
    return (await this.request<{ simPhones: SimPhone[] }>(SIM_PHONES_QUERY, {})).simPhones;
  }
  async simThread(phoneId: string, limit = 100): Promise<SimMessage[]> {
    return (await this.request<{ simThread: SimMessage[] }>(SIM_THREAD_QUERY, { phoneId, limit })).simThread;
  }
  async simSend(input: SimSendInput): Promise<SimMessage> {
    return (await this.request<{ simSend: SimMessage }>(SIM_SEND_MUTATION, { input })).simSend;
  }
  async simUploadUrl(phoneId: string, kind: MediaKind, contentType: string): Promise<SimUploadUrl> {
    return (await this.request<{ simUploadUrl: SimUploadUrl }>(SIM_UPLOAD_URL_MUTATION, { phoneId, kind, contentType })).simUploadUrl;
  }
  onSimMessage(phoneId: string, cb: (m: SimMessage) => void): () => void {
    if (!this.subscribeFn) throw new Error("onSimMessage: no subscription transport configured (AppSync wiring lands in T09)");
    return this.subscribeFn(phoneId, cb);
  }

  /** Upload a file to the presigned URL, then return its media key. */
  async uploadMedia(phoneId: string, kind: MediaKind, file: Blob, durationS?: number): Promise<string> {
    const contentType = file.type || (kind === "audio" ? "audio/ogg" : "image/jpeg");
    const { url, key } = await this.simUploadUrl(phoneId, kind, contentType);
    const put = await this.fetchImpl(url, { method: "PUT", headers: { "content-type": contentType }, body: file });
    if (!put.ok) throw new Error(`Upload failed (${put.status})`);
    registerMedia(key, { url: URL.createObjectURL(file), durationS, mimeType: contentType });
    return key;
  }
}
