import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests run against a running NexusAI stack:
 *   - Compose edge (default): http://localhost:8300   →  `make up`
 *   - Vite dev server:        NEXUS_E2E_BASE_URL=http://localhost:8305 (backend on 8301)
 */
const baseURL = process.env.NEXUS_E2E_BASE_URL ?? "http://localhost:8300";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  workers: 1,
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : [["list"]],
  use: {
    baseURL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
});
