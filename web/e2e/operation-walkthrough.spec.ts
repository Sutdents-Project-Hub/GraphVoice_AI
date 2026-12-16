import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";

// 非視覺操作走查：只用鍵盤完成主要任務、檢查 200% 縮放與螢幕閱讀器可取得的無障礙樹。
// 由自動化瀏覽器執行，連線 live backend；不是螢幕閱讀器實機或真人使用者測試。
const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100";

async function tabTo(page: Page, matches: () => boolean | Promise<boolean>, limit = 120) {
  for (let i = 0; i < limit; i++) {
    if (await matches()) return i;
    await page.keyboard.press("Tab");
  }
  throw new Error("鍵盤 Tab 找不到目標控制項");
}

const focusedName = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    if (!el || el === document.body || el === document.documentElement) return "";
    return `${el.getAttribute("aria-label") ?? ""} ${el.textContent ?? ""} ${(el as HTMLInputElement).placeholder ?? ""}`;
  });

const noHorizontalOverflow = (page: Page) =>
  page.evaluate(() => document.documentElement.scrollWidth <= document.documentElement.clientWidth + 1);

const focusIsVisible = (page: Page) =>
  page.evaluate(() => {
    const el = document.activeElement as HTMLElement | null;
    if (!el || el === document.body) return false;
    const style = getComputedStyle(el);
    return (style.outlineStyle !== "none" && parseFloat(style.outlineWidth) > 0) || style.boxShadow !== "none";
  });

test.beforeEach(async ({ request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；此走查須連線 live backend。");
});

test("只用鍵盤：選範例、聽狀態、查交點與負小數並追問另一條線", async ({ page }) => {
  await page.goto("/");
  await tabTo(page, async () => /相交的兩條直線/.test(await focusedName(page)));
  expect(await focusIsVisible(page)).toBe(true);
  await page.keyboard.press("Enter");
  await expect(page.getByText(/品質檢查通過/).first()).toBeVisible({ timeout: 30_000 });

  const summary = page.locator("main");
  const tree = await summary.ariaSnapshot();
  expect(tree).toMatch(/線 A/);
  expect(tree).toMatch(/線 B/);
  expect(tree).toMatch(/可見範圍/);

  const ask = async (question: string) => {
    await tabTo(page, async () => /例如/.test(await focusedName(page)));
    await page.keyboard.type(question);
    await tabTo(page, async () => /送出問題/.test(await focusedName(page)));
    await page.keyboard.press("Enter");
    const card = page.locator(".answer-card").last();
    await expect(card).toBeVisible({ timeout: 30_000 });
    return card;
  };
  await expect(await ask("兩條線在哪裡相交？")).toContainText(/交點/);
  await expect(await ask("線 A 在 x 等於負二點五時，y 是多少？")).toContainText(/-2\.5|−2\.5|負二點五/);
  await expect(await ask("另一條呢？")).toContainText(/線 B/);
  const status = await page.locator('[role="status"], [aria-live]').allInnerTexts();
  expect(status.join(" ")).toMatch(/\S/);
});

test("200% 縮放：主要流程不需水平捲動、焦點可見且 axe 無嚴重問題", async ({ browser }) => {
  // 1440 × 900 的螢幕放大 200% 等同 720 × 450 CSS px、裝置像素比 2。
  const context = await browser.newContext({ viewport: { width: 720, height: 450 }, deviceScaleFactor: 2 });
  const page = await context.newPage();
  await page.goto("/");
  expect(await noHorizontalOverflow(page)).toBe(true);
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByText(/品質檢查通過/).first()).toBeVisible({ timeout: 30_000 });
  expect(await noHorizontalOverflow(page)).toBe(true);
  await page.getByPlaceholder(/例如/).fill("x 等於 2 時，哪條線比較高？差多少？");
  await page.getByRole("button", { name: /送出問題/ }).click();
  await expect(page.locator(".answer-card").last()).toContainText(/較高|相差|比較/, { timeout: 30_000 });
  expect(await noHorizontalOverflow(page)).toBe(true);
  await page.locator(".advanced > summary").click();
  await page.getByRole("button", { name: /開啟教師核對模式/ }).click();
  await expect(page.getByRole("heading", { name: "核對圖框、刻度與線段" })).toBeVisible();
  expect(await noHorizontalOverflow(page)).toBe(true);
  await page.getByLabel("x 軸刻度第 1 點像素位置").focus();
  expect(await focusIsVisible(page)).toBe(true);
  await page.getByRole("button", { name: "載入評測證據" }).click();
  await expect(page.getByRole("table").first()).toBeVisible({ timeout: 30_000 });
  expect(await noHorizontalOverflow(page)).toBe(true);
  const results = await new AxeBuilder({ page }).analyze();
  expect(results.violations.filter((v) => v.impact === "serious" || v.impact === "critical")).toEqual([]);
  await context.close();
});

test("顏色不是唯一提示：線名、狀態與拒答原因都有文字", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: /刻度不足的座標圖/ }).click();
  const status = page.locator("#scene-info .status-tag");
  await expect(status).toHaveText("需要教師核對", { timeout: 30_000 });
  await expect(status).toBeVisible();
  const tree = await page.locator("main").ariaSnapshot();
  expect(tree).toMatch(/核對|無法/);
  await page.getByRole("button", { name: /清除圖表/ }).click();
  const dialog = page.getByRole("dialog", { name: "要清除目前圖表嗎？" });
  await expect(dialog.getByRole("button", { name: "保留圖表" })).toBeFocused();
  await dialog.getByRole("button", { name: "清除所有資料" }).click();
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByText(/品質檢查通過/).first()).toBeVisible({ timeout: 30_000 });
  const lines = await page.locator(".series-row").allInnerTexts();
  expect(lines.join(" ")).toMatch(/線 A[\s\S]*可見範圍/);
});

for (const title of ["兩條上升的直線", "藍紫線與橘線"]) {
  test(`課本範例重新辨識並顯示回傳的刻度、殘差與直線式 · ${title}`, async ({ page }) => {
    await page.goto("/");
    const parsed = page.waitForResponse(response => response.url().endsWith("/v1/scenes") && response.request().method() === "POST");
    await page.getByRole("button", { name: title }).press("Enter");
    const { scene } = await (await parsed).json();
    expect(scene.quality.status).toBe("ready");
    await expect(page.locator("#scene-title")).toBeFocused();
    const steps = page.locator(".reading ol");
    await expect(steps).toContainText("找到圖框");
    await expect(steps).not.toContainText("像素");
    await expect(page.locator(".overlay-tick, .overlay-plot")).toHaveCount(0);
    await expect(page.locator(".overlay-fitted-line")).toHaveCount(2);
    await expect(page.getByRole("button", { name: /換一張圖/ })).toBeVisible();
    for (const axis of ["x", "y"]) {
      const { anchors, independent_checks: checks } = scene.axes[axis];
      const ticks = [...anchors, ...checks].map(t => Number(t.value)).sort((a, b) => a - b);
      await expect(steps).toContainText(ticks.join("、"));
      const maximum = Math.max(...checks.map((t: { residual: number }) => Math.abs(t.residual)));
      const format = (n: number) => n.toLocaleString("zh-Hant-TW", { maximumFractionDigits: 2 });
      const limit = scene.quality.threshold_results.tick_residual_limits[axis];
      expect(limit).toBeGreaterThan(0);
      await expect(steps).toContainText(`最大誤差約 ${format(maximum)}，容許約 ${format(limit)} 以內`);
    }
    for (const line of scene.series) {
      await expect(steps).toContainText(line.estimate.m.toLocaleString("zh-Hant-TW", { maximumFractionDigits: 4 }));
    }
    await page.getByLabel("輸入問題").fill("交點在哪裡？");
    const answered = page.waitForResponse(response => response.url().endsWith("/questions"));
    await page.keyboard.press("Enter");
    const result = await (await answered).json();
    expect(result.status).toBe("answered");
    if (title === "藍紫線與橘線") expect(Number.isInteger(result.values.x)).toBe(false);
    await expect(page.locator(".answer-card")).toContainText(result.display_text);
    await expect(page.locator("#question-input")).toBeFocused();
  });
}
