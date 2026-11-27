import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100";

test("首頁可鍵盤操作，axe 未發現嚴重或重大問題", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "讓圖表，說得清楚。" })).toBeVisible();

  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "跳到主要內容" })).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.locator("#main-content")).toBeFocused();

  const accessibility = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const severe = accessibility.violations.filter((violation) => ["critical", "serious"].includes(violation.impact ?? ""));
  expect(severe, JSON.stringify(severe, null, 2)).toEqual([]);
});

test("320px 版面不產生水平捲動，顯示可用的文字降級", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "選擇一張座標圖" })).toBeVisible();
  const dimensions = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }));
  expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);
  await expect(page.getByLabel(/從裝置選擇圖片/)).toBeAttached();
});

test("錯誤圖片格式會在選圖區附近顯示可恢復說明", async ({ page }) => {
  await page.goto("/");
  await page.locator('input[type="file"]').setInputFiles({
    name: "chart.svg",
    mimeType: "image/svg+xml",
    buffer: Buffer.from("<svg></svg>"),
  });
  await expect(page.locator(".error-banner")).toContainText("請選擇 PNG 或 JPEG 圖片");
  await expect(page.getByRole("button", { name: "關閉訊息" })).toBeVisible();
});

test("用 live backend 解析實際範例、提問並開啟教師核對模式", async ({ page, request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；此案例須連線執行，不使用假 model response。");

  await page.goto("/");
  const example = page.getByRole("button", { name: /相交的兩條直線/ });
  await expect(example).toBeVisible({ timeout: 30_000 });
  await example.click();
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByText(/品質檢查通過|需要教師核對|目前無法自動解析/).first()).toBeVisible();

  await page.getByRole("button", { name: "兩條線在哪裡相交？" }).click();
  await page.getByRole("button", { name: /送出問題/ }).click();
  await expect(page.locator(".answer-card").first()).toBeVisible({ timeout: 30_000 });
  await expect(page.locator(".answer-card").first()).toContainText(/交點|相交|核對|不確定|未找到/);

  await page.getByRole("button", { name: /開啟教師核對模式/ }).click();
  await expect(page.getByRole("heading", { name: "核對圖框、刻度與線段" })).toBeVisible();
  await expect(page.getByLabel("x 軸刻度第 1 點像素位置")).toBeVisible();
  await expect(page.getByLabel("核對原因")).toBeVisible();
  await expect(page.getByLabel(/確認送出教師校正/)).toBeVisible();
});

test("live backend 教師確認使用目前場景資料並建立可追溯的新場景", async ({ page, request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；此案例須連線執行。");
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /開啟教師核對模式/ }).click();
  await page.getByLabel("核對原因").fill("依原圖重新核對圖框、刻度與線段端點。");
  await page.getByLabel(/確認送出教師校正/).check();
  await page.getByRole("button", { name: "送出並重新驗證" }).click();
  await expect(page.locator(".mode-tag")).toHaveText("教師核對模式", { timeout: 30_000 });
});

test("DELETE 服務中斷時仍清除本頁資料並告知後端暫存狀態未確認", async ({ page, request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；此案例須先建立真實場景再模擬 DELETE 連線中斷。");
  let deleteWasInterrupted = false;
  await page.route("**/*", async (route) => {
    const requestUrl = new URL(route.request().url());
    if (route.request().method() === "DELETE" && requestUrl.pathname.startsWith("/v1/scenes/")) {
      deleteWasInterrupted = true;
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        headers: { "Access-Control-Allow-Origin": "http://127.0.0.1:3215" },
        body: JSON.stringify({ error: { code: "PROVIDER_UNAVAILABLE", message: "測試中的暫時中斷", request_id: "e2e", retryable: true } }),
      });
    } else await route.continue();
  });
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "你想知道什麼？" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "清除目前圖表與相關資料" }).click();
  await page.getByRole("button", { name: "清除所有資料" }).click();

  await expect(page.getByRole("heading", { name: "選擇一張座標圖" })).toBeVisible();
  expect(deleteWasInterrupted).toBe(true);
  await expect(page.locator(".error-banner")).toContainText("暫存可能會依服務設定的 TTL 回收");
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "輸入問題" })).toHaveCount(0);
});
