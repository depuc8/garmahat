import { describe, expect, it, vi } from "vitest";
import { SimClient } from "./client";

const ok = (body: unknown) => new Response(JSON.stringify(body), { status: 200 });

describe("media upload flow", () => {
  it("simUploadUrl (AWSJSON string + length header) → PUT → returns key for simSend", async () => {
    globalThis.URL.createObjectURL = vi.fn(() => "blob:x");
    const calls: { url: string; init: RequestInit }[] = [];
    const fetchImpl = vi.fn(async (url: string | URL | Request, init?: RequestInit) => {
      calls.push({ url: String(url), init: init ?? {} });
      if (String(url) === "https://api.test/graphql") {
        return ok({ data: { simUploadUrl: JSON.stringify({ url: "https://s3.test/put", key: "sim-media/p1/KEY" }) } });
      }
      return new Response(null, { status: 200 });
    }) as unknown as typeof fetch;
    const client = new SimClient({ endpoint: "https://api.test/graphql", fetchImpl });
    const file = new Blob(["abc"], { type: "audio/ogg" });
    const key = await client.uploadMedia("p1", "audio", file, 2);
    expect(key).toBe("sim-media/p1/KEY");
    const gql = calls[0]!;
    expect(JSON.parse(gql.init.body as string).variables).toEqual({ phoneId: "p1", kind: "audio", contentType: "audio/ogg" });
    expect((gql.init.headers as Record<string, string>)["x-sim-content-length"]).toBe("3");
    expect(calls[1]).toMatchObject({ url: "https://s3.test/put", init: { method: "PUT", body: file } });
  });

  it("surfaces a failed PUT", async () => {
    const fetchImpl = vi.fn(async (url: string | URL | Request) =>
      String(url).includes("graphql")
        ? ok({ data: { simUploadUrl: JSON.stringify({ url: "https://s3.test/put", key: "k" }) } })
        : new Response(null, { status: 403 })) as unknown as typeof fetch;
    const client = new SimClient({ endpoint: "https://api.test/graphql", fetchImpl });
    await expect(client.uploadMedia("p1", "image", new Blob(["x"], { type: "image/png" }))).rejects.toThrow(/403/);
  });
});
