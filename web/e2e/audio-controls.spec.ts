import { expect, test } from "@playwright/test";

// UI regression only. Synthetic local audio, no microphone or transcription service.
test("重錄須重新確認，清空逐字稿後仍能鍵盤編輯", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 760 });
  await page.addInitScript(() => {
    Object.defineProperty(navigator.mediaDevices, "getUserMedia", {
      value: async () => {
        const context = new AudioContext();
        const output = context.createMediaStreamDestination();
        const oscillator = context.createOscillator();
        oscillator.connect(output);
        oscillator.start();
        return output.stream;
      },
    });
  });
  await page.route("**/v1/capabilities", route => route.fulfill({ json: { transcription: "local_whisper" } }));
  let requests = 0;
  await page.route("**/v1/transcriptions", route => {
    requests++;
    return route.fulfill({ json: { text: "測試逐字稿", confirmation_hints: [] } });
  });
  await page.route("**/v1/scenes/*/trace", route => route.abort());
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await page.getByRole("link", { name: "前往聽圖" }).click();
  await expect(page.locator("#exploration-title")).toBeFocused();
  await expect(page.getByRole("button", { name: "重新讀取" })).toBeVisible();

  const confirm = page.locator(".transcript-confirm input");
  const send = page.getByRole("button", { name: "確認並轉成文字" });
  for (const name of ["開始錄音", "重新錄音"]) {
    await page.getByRole("button", { name }).press("Enter");
    const stop = page.getByRole("button", { name: "停止錄音" });
    await expect(stop).toBeFocused();
    await expect(page.locator(".audio-clock")).toHaveText("00:01");
    await stop.press("Enter");
    await expect(confirm).toBeVisible();
    await expect(confirm).not.toBeChecked();
    await expect(send).toBeDisabled();
    await confirm.check();
  }
  expect(requests).toBe(0);
  await send.click();
  const editor = page.getByLabel("可編輯逐字稿");
  await expect(editor).toHaveValue("測試逐字稿");
  await editor.fill("");
  await expect(editor).toBeFocused();
  const use = page.getByRole("button", { name: /帶入問題欄/ });
  await expect(use).toBeDisabled();
  await editor.fill("兩條線在哪裡相交？");
  await use.click();
  await expect(page.locator("#question-input")).toBeFocused();
  await expect(page.locator("#question-input")).toHaveValue("兩條線在哪裡相交？");
  expect(requests).toBe(1);
  await page.getByRole("button", { name: "開始錄音" }).click();
  await expect(editor).toHaveCount(0);
  await page.getByRole("button", { name: "取消並清除錄音" }).click();
  await expect(page.getByRole("button", { name: "開始錄音" })).toBeVisible();
  await expect(confirm).toHaveCount(0);
  expect(requests).toBe(1);
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});
