import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:3100";

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results-webkit",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { outputFolder: "playwright-report-webkit", open: "never" }]],
  expect: { timeout: 10_000 },
  use: {
    baseURL,
    browserName: "webkit",
    locale: "es-ES",
    timezoneId: "Europe/Madrid",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [
    { name: "webkit-phone", use: { viewport: { width: 390, height: 844 } } },
    { name: "webkit-tablet", use: { viewport: { width: 1024, height: 768 } } },
  ],
  webServer: {
    command: "npm run dev:e2e",
    url: `${baseURL}/projects`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      NEXT_PUBLIC_API_URL: `${baseURL}/mock-api`,
      NEXT_PUBLIC_AUTH_DISABLED: "true",
      NEXT_DIST_DIR: ".next-e2e-webkit",
    },
  },
});
