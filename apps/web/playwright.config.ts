import { defineConfig } from "@playwright/test";

const baseURL = "http://127.0.0.1:3100";

const viewports = [
  { name: "phone-small", width: 360, height: 800 },
  { name: "phone-reference", width: 390, height: 844 },
  { name: "phone-large", width: 430, height: 932 },
  { name: "phone-landscape", width: 844, height: 390 },
  { name: "tablet", width: 768, height: 1024 },
  { name: "tablet-landscape", width: 1024, height: 768 },
  { name: "laptop", width: 1366, height: 768 },
  { name: "desktop", width: 1920, height: 1080 },
];

export default defineConfig({
  testDir: "./e2e",
  outputDir: "./test-results",
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"], ["html", { outputFolder: "playwright-report", open: "never" }]],
  expect: { timeout: 8_000 },
  use: {
    baseURL,
    locale: "es-ES",
    timezoneId: "Europe/Madrid",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: "retain-on-failure",
  },
  projects: viewports.map(({ name, width, height }) => ({
    name,
    use: { viewport: { width, height } },
  })),
  webServer: {
    command: "npm run dev:e2e",
    url: `${baseURL}/projects`,
    reuseExistingServer: false,
    timeout: 120_000,
    env: {
      NEXT_PUBLIC_API_URL: `${baseURL}/mock-api`,
      NEXT_PUBLIC_AUTH_DISABLED: "true",
      NEXT_DIST_DIR: ".next-e2e",
    },
  },
});
