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
export const SIM_MEDIA_URL_QUERY = /* GraphQL */ `
  query SimMediaUrl($phoneId: ID!, $mediaKey: String!) {
    simMediaUrl(phoneId: $phoneId, mediaKey: $mediaKey)
  }
`;
export const SIM_SEND_MUTATION = /* GraphQL */ `
  mutation SimSend($input: SimSendInput!) { simSend(input: $input) { phoneId id direction kind payload at } }
`;
export const SIM_UPLOAD_URL_MUTATION = /* GraphQL */ `
  mutation SimUploadUrl($phoneId: ID!, $kind: String!, $contentType: String!) {
    simUploadUrl(phoneId: $phoneId, kind: $kind, contentType: $contentType)
  }
`;
export const ON_SIM_MESSAGE_SUBSCRIPTION = /* GraphQL */ `
  subscription OnSimMessage($phoneId: ID!) { onSimMessage(phoneId: $phoneId) { phoneId id direction kind payload at } }
`;

/** Subscription transport: AppSync websocket (shared/live) or the mock store. onReconnect fires after a re-open so callers can refetch. */
export type SubscribeFn = (
  phoneId: string,
  onMessage: (m: SimMessage) => void,
  opts?: { onReconnect?: () => void },
) => () => void;

/** Sends one GraphQL operation and returns `data`. Default: fetch POST to `endpoint`. */
export type GqlRequest = <T>(query: string, variables: Record<string, unknown>, headers?: Record<string, string>) => Promise<T>;

export interface SimClientOptions {
  endpoint?: string;
  fetchImpl?: typeof fetch;
  subscribe?: SubscribeFn;
  request?: GqlRequest;
}

interface GqlResponse<T> { data?: T; errors?: { message: string }[] }

export interface SimMediaUrl { url: string; expiresAt: string }

export class SimClient {
  private readonly mediaUrls = new Map<string, { result: Promise<SimMediaUrl>; expiry: number }>();
  private readonly endpoint: string;
  private readonly fetchImpl: typeof fetch;
  private subscribeFn: SubscribeFn | undefined;
  private readonly requestImpl: GqlRequest | undefined;

  constructor(opts: SimClientOptions = {}) {
    this.requestImpl = opts.request;
    this.endpoint = opts.endpoint ?? "/graphql";
    this.fetchImpl = opts.fetchImpl ?? ((...a) => fetch(...a));
    this.subscribeFn = opts.subscribe;
  }

  setSubscribe(fn: SubscribeFn): void {
    this.subscribeFn = fn;
  }

  private async request<T>(query: string, variables: Record<string, unknown>, headers: Record<string, string> = {}): Promise<T> {
    if (this.requestImpl) return this.requestImpl<T>(query, variables, headers);
    const res = await this.fetchImpl(this.endpoint, {
      method: "POST",
      headers: { "content-type": "application/json", ...headers },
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
  simMediaUrl(phoneId: string, mediaKey: string): Promise<SimMediaUrl> {
    const key = JSON.stringify([phoneId, mediaKey]);
    const cached = this.mediaUrls.get(key);
    if (cached && cached.expiry > Date.now()) return cached.result;

    const entry = {
      expiry: Infinity,
      result: this.request<{ simMediaUrl: string | SimMediaUrl }>(SIM_MEDIA_URL_QUERY, { phoneId, mediaKey })
        .then(({ simMediaUrl: value }) => {
          const parsed = (typeof value === "string" ? JSON.parse(value) : value) as SimMediaUrl | null;
          const expiry = Date.parse(parsed?.expiresAt ?? "");
          if (!parsed?.url || !Number.isFinite(expiry) || expiry <= Date.now()) {
            throw new Error("simMediaUrl: invalid or expired response");
          }
          entry.expiry = expiry;
          return parsed;
        })
        .catch((error: unknown) => {
          this.mediaUrls.delete(key);
          throw error;
        }),
    };
    this.mediaUrls.set(key, entry);
    return entry.result;
  }

  async simSend(input: SimSendInput): Promise<SimMessage> {
    return (await this.request<{ simSend: SimMessage }>(SIM_SEND_MUTATION, { input })).simSend;
  }
  /** The backend signs the PUT for exactly `contentLength` bytes (header x-sim-content-length, max 5 MB). */
  async simUploadUrl(phoneId: string, kind: MediaKind, contentType: string, contentLength: number): Promise<SimUploadUrl> {
    const data = await this.request<{ simUploadUrl: string | SimUploadUrl }>(
      SIM_UPLOAD_URL_MUTATION,
      { phoneId, kind, contentType },
      { "x-sim-content-length": String(contentLength) },
    );
    // AWSJSON arrives as a JSON string.
    const v = data.simUploadUrl;
    const parsed = (typeof v === "string" ? JSON.parse(v) : v) as Partial<SimUploadUrl>;
    if (!parsed.url || !parsed.key) throw new Error("simUploadUrl: malformed response");
    return { url: parsed.url, key: parsed.key };
  }
  onSimMessage(phoneId: string, cb: (m: SimMessage) => void, opts?: { onReconnect?: () => void }): () => void {
    if (!this.subscribeFn) throw new Error("onSimMessage: no subscription transport configured");
    return this.subscribeFn(phoneId, cb, opts);
  }

  /** Upload a file to the presigned URL, then return its media key. */
  async uploadMedia(phoneId: string, kind: MediaKind, file: Blob, durationS?: number): Promise<string> {
    const contentType = file.type || (kind === "audio" ? "audio/ogg" : "image/jpeg");
    const { url, key } = await this.simUploadUrl(phoneId, kind, contentType, file.size);
    const put = await this.fetchImpl(url, { method: "PUT", headers: { "content-type": contentType }, body: file });
    if (!put.ok) throw new Error(`Upload failed (${put.status})`);
    registerMedia(key, { url: URL.createObjectURL(file), durationS, mimeType: contentType });
    return key;
  }
}
