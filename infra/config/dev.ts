export const dev = {
  stage: "dev",
  env: { account: "515138402412", region: "ap-south-1" },
  channel: { primary: "sim" },
  llm: { client: "stub", models: {} },
  timers: { scale: 1 },
  testing: { enabled: false },
  simMediaOrigins: ["http://localhost:5173", "http://localhost:5174", "http://localhost:5175"],
  lambda: { architecture: "x86_64" },
} as const;
