import { defineConfig, devices } from "@playwright/test";

// Needs a running stack. See docs/TESTING.md.
export default defineConfig({
  testDir: "./e2e",
  workers: 4,
  fullyParallel: true,
  timeout: 45_000,
  reporter: "list",
  use: { actionTimeout: 10_000, baseURL: process.env.E2E_URL ?? "http://127.0.0.1:4173", channel: process.env.E2E_CHANNEL, trace: "retain-on-failure" },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"], channel: process.env.E2E_CHANNEL } },
    { name: "tablet", use: { viewport: { width: 820, height: 1180 }, channel: process.env.E2E_CHANNEL }, grep: /responsive/ },
    { name: "mobile", use: { viewport: { width: 375, height: 740 }, hasTouch: true, channel: process.env.E2E_CHANNEL }, grep: /responsive/ },
  ],
});
