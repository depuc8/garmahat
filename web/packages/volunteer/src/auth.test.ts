import { describe, expect, it, vi } from "vitest";
import { createLiveAuth, takeLinkFromUrl } from "./auth";

const jwt = (exp: number) => `h.${btoa(JSON.stringify({ exp }))}.s`;
const memory = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k) };
};
const reply = (body: unknown, ok = true) => Promise.resolve({ ok, status: ok ? 200 : 400, json: () => Promise.resolve(body) } as Response);

describe("live auth", () => {
  it("runs CUSTOM_AUTH then answers the challenge and keeps the refresh token", async () => {
    const id = jwt(Math.floor(Date.now() / 1000) + 3600);
    const f = vi.fn()
      .mockImplementationOnce(() => reply({ Session: "sess" }))
      .mockImplementationOnce(() => reply({ AuthenticationResult: { IdToken: id, RefreshToken: "rt" } }));
    const storage = memory();
    const auth = createLiveAuth({ clientId: "cid", fetchImpl: f as unknown as typeof fetch, storage });
    const s = await auth.signIn("tok", "vol1");
    expect(s).toEqual({ token: id, volunteerId: "vol1" });
    expect(auth.current()?.token).toBe(id);
    expect(storage.getItem("garmahat.vol.refresh")).toBe("rt");
    const [url, init] = f.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("https://cognito-idp.ap-south-1.amazonaws.com/");
    expect((init.headers as Record<string, string>)["x-amz-target"]).toBe("AWSCognitoIdentityProviderService.InitiateAuth");
    expect(JSON.parse(init.body as string)).toMatchObject({ AuthFlow: "CUSTOM_AUTH", ClientId: "cid", AuthParameters: { USERNAME: "vol1" } });
    const second = f.mock.calls[1] as [string, RequestInit];
    expect(JSON.parse(second[1].body as string)).toMatchObject({ ChallengeName: "CUSTOM_CHALLENGE", Session: "sess", ChallengeResponses: { USERNAME: "vol1", ANSWER: "tok" } });
    auth.signOut();
  });

  it("gives a friendly error for a used or wrong token", async () => {
    const f = vi.fn().mockImplementationOnce(() => reply({ Session: "s" })).mockImplementationOnce(() => reply({ __type: "NotAuthorizedException" }, false));
    const auth = createLiveAuth({ clientId: "cid", fetchImpl: f as unknown as typeof fetch, storage: memory() });
    await expect(auth.signIn("bad", "vol1")).rejects.toThrow(/ask your coordinator for a new link/i);
    expect(auth.current()).toBeNull();
  });

  it("restores from the refresh token after a reload, and signs out when refresh fails", async () => {
    const id = jwt(Math.floor(Date.now() / 1000) + 3600);
    const storage = memory();
    storage.setItem("garmahat.vol.refresh", "rt"); storage.setItem("garmahat.vol.user", "vol1");
    const ok = vi.fn().mockImplementation(() => reply({ AuthenticationResult: { IdToken: id } }));
    const auth = createLiveAuth({ clientId: "cid", fetchImpl: ok as unknown as typeof fetch, storage });
    expect((await auth.restore!())?.volunteerId).toBe("vol1");
    expect(JSON.parse((ok.mock.calls[0] as [string, RequestInit])[1].body as string)).toMatchObject({ AuthFlow: "REFRESH_TOKEN_AUTH", AuthParameters: { REFRESH_TOKEN: "rt" } });
    auth.signOut();
    storage.setItem("garmahat.vol.refresh", "rt"); storage.setItem("garmahat.vol.user", "vol1");
    const bad = createLiveAuth({ clientId: "cid", fetchImpl: (() => reply({}, false)) as unknown as typeof fetch, storage });
    expect(await bad.restore!()).toBeNull();
    expect(storage.getItem("garmahat.vol.refresh")).toBeNull();
  });
});

describe("takeLinkFromUrl", () => {
  it("reads #u=&t= and strips the fragment", () => {
    const replace = vi.fn();
    expect(takeLinkFromUrl({ pathname: "/v/", search: "", hash: "#u=vol1&t=secret" }, replace)).toEqual({ volunteerId: "vol1", token: "secret" });
    expect(replace).toHaveBeenCalledWith("/v/");
  });
  it("returns null with no link", () => {
    expect(takeLinkFromUrl({ pathname: "/v/", search: "", hash: "" })).toBeNull();
  });
});
