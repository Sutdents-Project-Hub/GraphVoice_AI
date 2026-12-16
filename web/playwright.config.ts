import { defineConfig, devices } from "@playwright/test";

const demo = process.env.GRAPHVOICE_TEST_DEMO === "1";
const port = process.env.GRAPHVOICE_TEST_PORT ?? (demo ? "3216" : "3215");
const baseURL = process.env.GRAPHVOICE_TEST_BASE_URL || `http://127.0.0.1:${port}`;
const target = new URL(baseURL);
if (target.protocol !== "http:" || !["localhost", "127.0.0.1"].includes(target.hostname) ||
    target.origin !== baseURL || !target.port) throw new Error("請指定本機 HTTP 來源及埠號。");
if (demo) process.env.NEXT_PUBLIC_API_BASE_URL ??= "http://127.0.0.1:8101";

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
  webServer: demo ? undefined : {
    command: `node_modules/.bin/next dev --hostname ${target.hostname} --port ${target.port}`,
    url: baseURL,
    reuseExistingServer: !process.env.CI && !process.env.GRAPHVOICE_TEST_PORT && !process.env.GRAPHVOICE_TEST_BASE_URL,
    timeout: 120_000,
  },
});
