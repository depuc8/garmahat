export const dev = {
  stage: "dev",
  env: { account: "515138402412", region: "ap-south-1" },
  channel: { primary: "sim" },
  llm: { client: "stub", models: {} },
  timers: { scale: 1 },
  lambda: { architecture: "x86_64" },
} as const;
