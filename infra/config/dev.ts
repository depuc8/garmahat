export const dev = {
  stage: "dev",
  env: { account: "515138402412", region: "ap-south-1" },
  channel: { primary: "sim" },
  llm: { client: "stub", models: {} },
  routing: {
    matrix: "straight" as "straight" | "location",
    speedsMps: { walking: 1.25, two_wheeler: 6, car: 7 },
    stalePenaltyS: 300,
    radiiM: [4000, 8000, 12000, 18000],
    levels: {
      CRITICAL: { count: 3, ttlS: 120 },
      HIGH: { count: 2, ttlS: 240 },
      MEDIUM: { count: 1, ttlS: 240 },
      LOW: { count: 1, ttlS: 240 },
    },
  },
  timers: { scale: 1 },
  testing: { enabled: false },
  // The deployed dashboard (Amplify) uploads simulator media straight to S3 with presigned PUTs.
  simMediaOrigins: ["https://main.d2lai7t6jdi97c.amplifyapp.com", "http://localhost:5173", "http://localhost:5174", "http://localhost:5175"],
  lambda: { architecture: "x86_64" },
} as const;
