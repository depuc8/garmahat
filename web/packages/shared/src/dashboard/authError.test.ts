import { describe, expect, it } from "vitest";
import { isAuthError } from "./authError";

describe("isAuthError", () => {
  it("recognises GraphQL authorisation errors", () => {
    expect(isAuthError("Error: Not Authorized to access mapSnapshot on type Query")).toBe(true);
    expect(isAuthError(new Error("Unauthorized"))).toBe(true);
    expect(isAuthError("Not Authorised")).toBe(true);
  });
  it("ignores other errors", () => {
    expect(isAuthError("GraphQL HTTP 500")).toBe(false);
    expect(isAuthError(null)).toBe(false);
  });
});
