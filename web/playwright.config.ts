import { defineConfig, devices } from "@playwright/test";

const baseURL = "http://127.0.0.1:3215";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  // 所有測試共用同一個 live backend（同時解析上限 2 張），依序執行避免互相占用。
  workers: 1,
  retries: 0,
  reporter: "list",
  use: {
    baseURL,
    browserName: "chromium",
    channel: "chrome",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop-chrome", use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } } },
  ],
  webServer: {
    command: "node_modules/.bin/next dev --hostname 127.0.0.1 --port 3215",
    url: baseURL,
    reuseExistingServer: !process.env.CI,
    timeout: 120_000,
  },
});
