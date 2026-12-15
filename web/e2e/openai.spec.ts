import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

test("本頁 OpenAI 設定以鍵盤操作，未授權的圖與問題留在本機，清除所有資料會清除設定", async ({ page, context }) => {
  const capabilities = page.waitForResponse(r => r.url().endsWith("/v1/capabilities") && r.request().method() === "GET");
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto("/");
  const summary = page.locator(".openai-panel summary");
  if (!(await (await capabilities).json()).session_openai) {
    await expect(page.getByRole("button", { name: /相交的兩條直線/ })).toBeVisible();
    await expect(summary).toHaveCount(0);
    return;
  }

  // Never authorize cloud transport in browser tests, even when running against a real local server.
  await page.route("**/v1/scenes**", route =>
    route.request().headers()["x-graphvoice-use-provider"] ? route.abort() : route.continue());
  const key = "offline-placeholder";
  const logs: string[] = [];
  page.on("console", message => logs.push(message.text()));
  await summary.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  const field = page.getByLabel("OpenAI API 金鑰");
  await expect(field).toBeFocused();
  await expect(field).toHaveAttribute("type", "password");
  await expect(page.getByLabel(/模型（推理/)).toHaveValue("gpt-5.4-mini");
  const budget = page.getByLabel(/本次上限/);
  await expect(budget).toHaveValue("5");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  const scan = await new AxeBuilder({ page }).include(".openai-panel").analyze();
  expect(scan.violations.filter(v => ["critical", "serious"].includes(v.impact ?? ""))).toEqual([]);
  await field.fill(key);
  await budget.fill("21");
  await budget.press("Enter");
  expect(await budget.evaluate(input => (input as HTMLInputElement).validity.rangeOverflow)).toBe(true);
  await expect(field).toHaveValue(key);
  await budget.fill("1");
  const saved = page.waitForResponse(r => r.url().endsWith("/v1/session/openai") && r.request().method() === "POST");
  await budget.press("Enter");
  const response = await saved;
  expect(response.ok()).toBe(true);
  expect(await response.text()).not.toContain(key);
  await expect(summary).toContainText("剩餘 1／1 次");
  await expect(summary).toBeFocused();
  await expect(page.getByLabel(/我同意將下一張圖片/)).not.toBeChecked();
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage, document.cookie, location.href]))).not.toContain(key);
  const other = await context.newPage();
  await other.goto("/");
  await expect(other.locator(".openai-panel summary")).not.toContainText("剩餘");
  await expect(other.getByLabel(/我同意將下一張圖片/)).toHaveCount(0);
  await other.close();

  await page.getByLabel(/我同意將下一張圖片/).check();
  await page.getByRole("button", { name: "清除 OpenAI 設定" }).click();
  await expect(summary).toBeFocused();
  await expect(field).toBeEnabled();
  await expect(field).toHaveValue("");
  await field.fill(key);
  await budget.fill("1");
  await budget.press("Enter");
  await expect(summary).toContainText("剩餘 1／1 次");
  await expect(page.getByLabel(/我同意將下一張圖片/)).not.toBeChecked();

  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.locator("#question-input")).toBeVisible({ timeout: 30000 });
  await expect(page.getByLabel(/我同意必要時將本題文字/)).not.toBeChecked();
  await page.locator("#question-input").fill("兩條線在哪裡相交？");
  await page.locator("#question-input").press("Enter");
  await expect(page.locator(".answer-card").first()).toBeVisible();
  await expect(summary).toContainText("剩餘 1／1 次");
  await page.getByRole("button", { name: "清除圖表與相關資料" }).click();
  const cleared = page.waitForResponse(r => r.url().endsWith("/v1/session/openai") && r.request().method() === "DELETE");
  await page.getByRole("button", { name: "清除所有資料" }).click();
  expect((await cleared).status()).toBe(204);
  await expect(page.getByText("已清除本頁的 OpenAI 設定。")).toBeVisible();
  await expect(field).toHaveValue("");
  expect(logs.join(" ")).not.toContain(key);
});
