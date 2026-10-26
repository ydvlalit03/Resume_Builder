import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests against the real stack (HLD §11): this app, the FastAPI backend, Postgres
 * and the compiler. Start the backend first (see the README), then run `pnpm e2e`.
 */
export default defineConfig({
  testDir: "e2e",
  fullyParallel: false,
  retries: 0,
  reporter: "list",
  use: {
    baseURL: "http://localhost:3000",
    trace: "retain-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: {
    command: "pnpm dev",
    url: "http://localhost:3000",
    reuseExistingServer: true,
  },
});
