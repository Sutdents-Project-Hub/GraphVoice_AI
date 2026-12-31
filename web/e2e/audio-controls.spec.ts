import { expect, test, type Page } from "@playwright/test";

test.use({ trace: "off" });

// UI regression only. Synthetic local audio, no microphone or transcription service.
async function recordingFlow(page: Page, hosted: boolean) {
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
  await page.route("**/v1/capabilities", route => route.fulfill({ json: { transcription: hosted ? "openai" : "local_whisper" } }));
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
    if (hosted) {
      await expect(confirm).toHaveCount(0);
      await expect(page.getByText(/錄音會送到 OpenAI/)).toHaveCount(1);
    } else {
      await expect(page.getByText(/本機 Whisper/)).toBeVisible();
      await expect(confirm).toBeVisible();
      await expect(confirm).not.toBeChecked();
      await expect(send).toBeDisabled();
      await confirm.check();
    }
    await expect(send).toBeEnabled();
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
}

test("本機網頁重錄須重新確認，清空逐字稿後仍能鍵盤編輯", async ({ page }) => {
  await recordingFlow(page, false);
});

test.describe("桌面版錄音", () => {
  const desktop = process.env.GRAPHVOICE_TEST_DESKTOP_URL;
  test.use(desktop ? { baseURL: desktop } : {});
  test("重錄須重新確認", async ({ page }) => {
    test.skip(!desktop, "請提供本機桌面入口 GRAPHVOICE_TEST_DESKTOP_URL");
    await recordingFlow(page, false);
  });
});

test.describe("雲端版錄音", () => {
  const url = process.env.GRAPHVOICE_TEST_HOSTED_URL;
  test.use({ baseURL: url, ignoreHTTPSErrors: true });
  test.beforeEach(async ({ page }) => {
    test.skip(!url, "請提供本機 HTTPS 整合測試入口 GRAPHVOICE_TEST_HOSTED_URL");
    if (!url || !/^https:\/\/127[.]0[.]0[.]1:[0-9]+$/.test(url) || !process.env.GRAPHVOICE_TEST_PASSWORD) {
      throw new Error("僅允許 loopback HTTPS 與本次測試專用密碼");
    }
    const login = await page.request.post("/api/unlock", {
      data: { password: process.env.GRAPHVOICE_TEST_PASSWORD },
      headers: { Origin: url },
      maxRedirects: 0,
    });
    expect(login.status()).toBe(204);
  });

  test("重錄不重複勾選且不會自動送出，清空逐字稿後仍能鍵盤編輯", async ({ page }) => {
    await recordingFlow(page, true);
  });

  // The backend has no key here, so /speech really answers 503, as it will once the model is retired.
  test("雲端朗讀失敗時改用裝置的繁中語音，按 Esc 可停止", async ({ page }) => {
    await page.route("**/v1/capabilities", route => route.fulfill({ json: { speech: "openai" } }));
    await page.addInitScript(() => {
      Object.defineProperty(window, "speechSynthesis", { value: {
        getVoices: () => [{ name: "test", lang: "zh-TW", localService: true }],
        speak: (utterance: SpeechSynthesisUtterance) => { document.body.dataset.voice = utterance.voice?.lang; },
        cancel: () => { delete document.body.dataset.voice; },
      } });
      Object.defineProperty(window, "SpeechSynthesisUtterance", { value: class {} });
    });
    await page.goto("/");
    await page.getByRole("button", { name: /相交的兩條直線/ }).click();
    await page.locator("#question-input").fill("交點在哪裡？");
    await page.locator("#question-input").press("Enter");
    const speech = page.waitForResponse("**/v1/speech");
    await page.getByRole("button", { name: "朗讀答案" }).click();
    expect((await speech).status()).toBe(503);
    await expect(page.locator("body")).toHaveAttribute("data-voice", "zh-TW");
    await page.keyboard.press("Escape");
    await expect(page.locator("body")).not.toHaveAttribute("data-voice");
  });
});
