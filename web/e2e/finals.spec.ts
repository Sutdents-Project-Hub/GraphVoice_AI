import { readFile } from "node:fs/promises";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { expect, test, type Page } from "@playwright/test";

async function ask(page: Page, text: string) {
  const box = page.locator("#question-input");
  await box.fill(text);
  const response = page.waitForResponse(r => r.url().endsWith("/questions"));
  await box.press("Enter");
  const answer = await (await response).json();
  await expect(page.locator(".answer-card").last()).toContainText(text);
  return answer;
}

test("練習頁改截距後上傳同名的正常與錯刻度圖片，分別得到估計與拒答", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto(pathToFileURL(resolve("../docs/delivery/graph-lab.html")).href);
  await page.selectOption("#a", { index: 1 });
  await page.selectOption("#b", { index: 3 });
  await page.locator("#proof summary").click();
  await expect(page.locator("#answer")).toContainText("x ＝ 2，y ＝ 0");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  async function image(id: string) {
    const received = page.waitForEvent("download");
    await page.locator(id).click();
    return readFile(await (await received).path());
  }
  const normal = await image("#normal");
  const altered = await image("#fault");
  await page.getByText("記下我的推算和實測").click();
  await page.locator("#my-x").fill("2");
  await page.locator("#my-y").fill("0");
  await page.locator("#work").fill("測試推算");
  await page.locator("#observed").fill("測試觀察");
  const notes = (await image("#notes button")).toString();
  expect(notes).toContain("我的預測　x ＝ 2，y ＝ 0");
  expect(notes).toContain("測試觀察");
  expect(notes).not.toContain("本題 x");
  await page.selectOption("#b", { index: 2 });
  await expect(page.locator("#observed")).toHaveValue("");
  await page.goto("/");
  await expect(page.getByRole("button", { name: /相交的兩條直線/ })).toBeVisible();
  async function upload(buffer: Buffer) {
    const response = page.waitForResponse(r => r.url().endsWith("/v1/scenes") && r.request().method() === "POST");
    await page.locator('input[type="file"]').setInputFiles({ name: "graph.png", mimeType: "image/png", buffer });
    return (await (await response).json()).scene.quality;
  }
  expect(await upload(normal)).toMatchObject({ status: "ready" });
  const answer = await ask(page, "兩條線在哪裡相交？");
  expect(answer.status).toBe("answered");
  expect(Math.abs(answer.values.x - 2)).toBeLessThan(0.1);
  expect(Math.abs(answer.values.y)).toBeLessThan(0.1);
  await page.getByText("這個答案怎麼算？").click();
  await expect(page.locator(".answer-evidence")).toContainText("重算 256 次");
  await page.getByRole("button", { name: "清除圖表與相關資料" }).click();
  await page.getByRole("button", { name: "清除所有資料" }).click();
  expect(await upload(altered)).toMatchObject({ reason_codes: expect.arrayContaining(["X_TICK_RESIDUAL"]) });
  await expect(page.locator(".reason-list")).toContainText("刻度");
  await expect(page.locator("#scene-title")).toHaveAccessibleDescription(/刻度/);
  await expect(page.locator("#question-input, .answer-card, #exploration-step")).toHaveCount(0);
});

test("拒絕反查，聽圖和按方向鍵不改變上一題，換線追問仍可指定新 x", async ({ page }) => {
  let turns = 0;
  page.on("request", r => { if (r.url().endsWith("/questions") && r.method() === "POST") turns++; });
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  for (const [question, hint] of [
    ["線 A 在 x=1 和線 B 呢", "只指定一條線"],
    ["線A在x為1/2時", "整數或小數"],
  ]) {
    const result = await ask(page, question);
    expect(result.status).toBe("needs_clarification");
    expect(result.speech_text).toContain(hint);
    await expect(page.locator(".answer-card").last()).toContainText(hint);
    await expect(page.locator(".answer-card").last()).not.toContainText("反查");
  }
  const reverse = await ask(page, "線 A 在 y 等於 1 時，x 是多少？");
  expect(reverse.intent.intent).toBe("clarify");
  await expect(page.locator(".answer-card").last()).toContainText("無法由 y 反查 x");
  await expect(page.locator(".answer-coordinate")).toHaveCount(0);
  const first = await ask(page, "線 A 在 x=2 時，y 是多少？");
  expect(first.status).toBe("answered");
  const beforeTrace = turns;
  const slider = page.getByRole("slider", { name: /沿 x 軸探索/ });
  await page.getByRole("button", { name: "聽兩線走勢" }).click();
  await expect(slider).toHaveValue("1", { timeout: 3000 });
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "聽兩線走勢" })).toBeVisible();
  await slider.press("End");
  await expect(slider).toHaveValue("10");
  await page.locator(".trace-table summary").click();
  await expect(page.locator(".trace-table li")).toHaveCount(11);
  expect(turns).toBe(beforeTrace);
  const other = await ask(page, "另一條呢？");
  expect(other.status).toBe("answered");
  expect(other.values.series_id).not.toBe(first.values.series_id);
  expect(other.intent.x).toBe(2);
  const again = await ask(page, "另一條在 x=3 呢？");
  expect(again.status).toBe("answered");
  expect(again.values.series_id).toBe(first.values.series_id);
  expect(again.intent.x).toBe(3);
  expect(turns).toBe(6);
});
