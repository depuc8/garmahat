import { defineConfig } from "vitest/config";

export default defineConfig({
  test: { globalSetup: ["./test/cleanup-synth.ts"],
    // Each test synthesizes the whole app; CI runners need more than the 5 s default.
    testTimeout: 60_000 },
});
