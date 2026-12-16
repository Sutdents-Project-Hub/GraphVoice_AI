import { expect, test, type Page } from "@playwright/test";

import { auditVisual, type VisualIssue } from "./visual-audit";

// 在四種寬度走過主要畫面狀態，量測孤字、行首標點、圖示對齊、文字溢出與破圖。
// 截圖存到 test-results/visual/ 供人工比對；連線 live backend。
const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100";
const widths = [1440, 1024, 768, 390];

test.beforeEach(async ({ request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；版面檢查須走過真實解析結果。");
});

async function snap(page: Page, width: number, state: string, found: VisualIssue[]) {
  await page.waitForTimeout(250);
  for (const issue of await auditVisual(page)) found.push({ ...issue, where: `[${width} ${state}] ${issue.where}` });
  await page.screenshot({ path: `test-results/visual/${width}-${state}.png`, fullPage: true });
}

async function ask(page: Page, question: string) {
  const input = page.getByPlaceholder(/例如/);
  await input.fill(question);
  const before = await page.locator(".answer-card").count();
  await page.getByRole("button", { name: /送出問題/ }).click();
  await expect(page.locator(".answer-card")).toHaveCount(before + 1, { timeout: 30_000 }).catch(async () => {
    await expect(page.locator(".answer-card").first()).toBeVisible({ timeout: 30_000 });
  });
}

for (const width of widths) {
  test(`版面品質 ${width}px`, async ({ page }) => {
    test.setTimeout(180_000);
    await page.setViewportSize({ width, height: 900 });
    const found: VisualIssue[] = [];
    await page.goto("/unlock");
    await expect(page.getByLabel("工作台密碼")).toBeVisible();
    await snap(page, width, "00-unlock", found);
    await page.goto("/");
    await expect(page.getByRole("button", { name: /相交的兩條直線/ })).toBeVisible();
    await snap(page, width, "01-home", found);

    await page.getByRole("button", { name: /相交的兩條直線/ }).click();
    await expect(page.getByText(/品質檢查通過/).first()).toBeVisible({ timeout: 30_000 });
    await snap(page, width, "02-scene", found);
    const plot = await page.locator(".graph-media img").evaluate((node: HTMLImageElement) => ({
      width: node.clientWidth, height: node.clientHeight, ratio: node.naturalWidth / node.naturalHeight,
      available: node.closest(".image-pane")!.clientWidth,
    }));
    expect(plot.width).toBeGreaterThan(plot.available * 0.9);
    expect(plot.height).toBeLessThanOrEqual(680);
    expect(Math.abs(plot.width - plot.height * plot.ratio)).toBeLessThan(2);
    const rows = await page.locator(".series-data").evaluateAll(nodes =>
      nodes.map(node => [...node.children].map(child => child.getBoundingClientRect().left)));
    expect(rows).toHaveLength(2);
    expect(rows[0]).toEqual(rows[1]);
    if (width === 390) expect(new Set(rows[0]).size).toBe(1);

    await ask(page, "兩條線在哪裡相交？");
    await snap(page, width, "03-answer-intersection", found);
    await ask(page, "x 等於 2 時，哪條線比較高？差多少？");
    await snap(page, width, "04-answer-compare", found);

    await page.locator(".advanced > summary").click();
    await page.getByRole("button", { name: /開啟教師核對模式/ }).click();
    await expect(page.getByRole("heading", { name: "核對圖框、刻度與線段" })).toBeVisible();
    await snap(page, width, "05-teacher", found);

    const evidenceToggle = page.getByRole("button", { name: /展開證據/ });
    if (await evidenceToggle.count()) {
      await evidenceToggle.click();
      await snap(page, width, "06-evidence", found);
    }

    await page.getByRole("button", { name: "載入評測證據" }).click();
    await expect(page.getByRole("table").first()).toBeVisible({ timeout: 30_000 });
    await snap(page, width, "07-evaluation", found);

    await page.getByRole("button", { name: /清除圖表/ }).click();
    await expect(page.getByRole("dialog", { name: "要清除目前圖表嗎？" })).toBeVisible();
    await snap(page, width, "08-clear-dialog", found);
    await page.getByRole("dialog").getByRole("button", { name: "清除所有資料" }).click();

    await page.getByRole("button", { name: /刻度不足的座標圖/ }).click();
    await expect(page.getByText(/需要教師核對/).first()).toBeVisible({ timeout: 30_000 });
    await snap(page, width, "09-refusal", found);

    const unique = [...new Map(found.map((issue) => [`${issue.kind}${issue.where}${issue.detail}`, issue])).values()];
    expect(unique, unique.map((issue) => `${issue.kind} ${issue.where} ${issue.detail}`).join("\n")).toEqual([]);
  });
}
