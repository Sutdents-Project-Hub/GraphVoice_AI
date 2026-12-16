import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const desktop = process.env.GRAPHVOICE_TEST_DESKTOP_URL;
test.use({ trace: "off", ...(desktop ? { baseURL: desktop } : {}) });
const key = "sk-test-not-a-real-key";
test.skip(!desktop, "本機金鑰與語音檢查只存在於桌面版，請指定 GRAPHVOICE_TEST_DESKTOP_URL。");
const skip = "先不用，直接開始";

test("第一頁可跳過、重新整理後再次出現，設定被拒或斷線也能離線開始", async ({ page, context }) => {
  if (!desktop) {
    await page.route("**/v1/capabilities", async route => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...await response.json(), session_openai: true } });
    });
  }
  const calls: string[] = [];
  await page.route("**/v1/session/openai", route => {
    calls.push(route.request().method());
    return calls.length === 1 ? route.fulfill({ status: 403, json: {} }) : route.abort();
  });
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto("/");
  const heading = page.getByRole("heading", { name: /設定 OpenAI API/ });
  await expect(heading).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  const scan = await new AxeBuilder({ page }).include(".first-run").analyze();
  expect(scan.violations.filter(v => ["critical", "serious"].includes(v.impact ?? ""))).toEqual([]);
  const storage = async () => ({
    state: await context.storageState({ indexedDB: true }),
    tab: await page.evaluate(() => JSON.stringify(sessionStorage)), url: page.url(),
  });
  const before = await storage();
  const offline = page.getByRole("button", { name: skip });
  await offline.press("Enter");
  await expect(page.locator("#page-title")).toBeFocused();
  expect(calls).toEqual([]);
  expect(await storage()).toEqual(before);
  await page.reload();
  await expect(heading).toBeFocused();
  const field = page.getByLabel("OpenAI API 金鑰");
  await expect(field).toHaveAttribute("type", "password");
  await field.fill("bad");
  await field.press("Enter");
  await expect(page.getByRole("main").getByRole("alert")).toContainText("請輸入");
  expect(calls).toEqual([]);
  for (const message of ["拒絕此來源", "無法確認"]) {
    await field.fill(key);
    await page.getByRole("button", { name: "設定並開始" }).click();
    await expect(page.getByRole("main").getByRole("alert")).toContainText(message);
    await expect(heading).toBeVisible();
    await expect(field).toHaveValue("");
    expect((await page.locator("body").innerText()).includes(key)).toBe(false);
    expect(await storage()).toEqual(before);
  }
  await offline.click();
  await expect(page.locator("#page-title")).toBeFocused();
  await expect(page.locator("#key-status")).toContainText("已進入離線模式");
  expect(calls).toEqual(["POST", "POST"]);
});

test("本頁 OpenAI 設定以鍵盤操作，未授權的圖與問題留在本機，清除所有資料會清除設定", async ({ page, context }) => {
  const capabilities = page.waitForResponse(r => r.url().endsWith("/v1/capabilities") && r.request().method() === "GET");
  await page.setViewportSize({ width: 320, height: 760 });
  await page.goto("/");
  const summary = page.locator(".openai-panel summary");
  if (!(await (await capabilities).json()).session_openai) {
    await expect(page.getByRole("button", { name: /相交的兩條直線/ })).toBeVisible();
    await expect(summary).toHaveCount(0);
    await expect(page.getByText(skip)).toHaveCount(0);
    return;
  }

  // Never authorize cloud transport in browser tests, even when running against a real local server.
  await page.route("**/v1/scenes**", route =>
    route.request().headers()["x-graphvoice-use-provider"] ? route.abort() : route.continue());
  await page.getByText(skip).click();
  const logs: string[] = [];
  page.on("console", message => logs.push(message.text()));
  await summary.focus();
  await page.keyboard.press("Enter");
  await page.keyboard.press("Tab");
  const field = page.getByLabel("OpenAI API 金鑰");
  await expect(field).toBeFocused();
  await expect(field).toHaveAttribute("type", "password");
  await expect(field).toHaveAttribute("autocomplete", "off");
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
  expect((await field.inputValue()) === key).toBe(true);
  await budget.fill("1");
  const saved = page.waitForResponse(r => r.url().endsWith("/v1/session/openai") && r.request().method() === "POST");
  await budget.press("Enter");
  const response = await saved;
  expect(response.ok()).toBe(true);
  expect((await response.text()).includes(key)).toBe(false);
  await expect(summary).toContainText("剩餘 1／1 次");
  await expect(summary).toBeFocused();
  await expect(page.getByLabel(/我同意將下一張圖片/)).not.toBeChecked();
  expect(await page.evaluate(() => JSON.stringify([localStorage, sessionStorage, document.cookie, location.href]))).not.toContain(key);
  const other = await context.newPage();
  await other.goto("/");
  await other.getByText(skip).click();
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
  expect(logs.some(log => log.includes(key))).toBe(false);
});

test("第一頁暫存成功後仍須逐次同意，重新整理不沿用設定", async ({ page, context }) => {
  if (!desktop) {
    await page.route("**/v1/capabilities", async route => {
      const response = await route.fetch();
      await route.fulfill({ response, json: { ...await response.json(), session_openai: true } });
    });
    await page.route("**/v1/session/openai", route => route.request().method() === "POST"
      ? route.fulfill({ json: { config_id: crypto.randomUUID(), model: "gpt-5.4-mini", budget: 5, ttl_seconds: 1800 } })
      : route.fulfill({ status: 204 }));
  }
  await page.goto("/");
  const field = page.getByLabel("OpenAI API 金鑰");
  await expect(field).toBeVisible();
  await page.keyboard.press("Tab");
  await expect(field).toBeFocused();
  const before = await context.storageState({ indexedDB: true });
  await field.fill(key);
  const saved = page.waitForResponse(r => r.url().endsWith("/v1/session/openai") && r.request().method() === "POST");
  await field.press("Enter");
  const response = await saved;
  expect(response.ok()).toBe(true);
  expect((await response.text()).includes(key)).toBe(false);
  await expect(page.locator("#page-title")).toBeFocused();
  await expect(page.locator(".openai-panel summary")).toContainText("剩餘 5／5 次");
  await expect(page.getByLabel(/我同意將下一張圖片/)).not.toBeChecked();
  expect(await context.storageState({ indexedDB: true })).toEqual(before);
  expect(await page.evaluate(() => sessionStorage.length)).toBe(0);
  await page.reload();
  await expect(page.getByText(skip)).toBeVisible();
  await expect(field).toHaveValue("");
});

for (const scenario of ["preview", "windows", "macos", "linux"] as const) {
  test(`台灣中文語音檢查與跳過：${scenario}`, async ({ page }) => {
    await page.route("**/v1/capabilities", async route => {
      const response = await route.fetch();
      await route.fulfill({ response, json: {
        ...await response.json(), session_openai: true, platform: scenario === "preview" ? "macos" : scenario,
      } });
    });
    await page.addInitScript(() => {
      const synth = new EventTarget();
      const voices = [
        { localService: false, lang: "zh-TW", name: "遠端語音" },
        { localService: true, lang: "zh-CN", name: "其他語音" },
      ];
      Object.assign(synth, {
        getVoices: () => voices,
        speak: (sample: SpeechSynthesisUtterance) => {
          document.body.dataset.preview = sample.voice?.name + sample.text;
        },
        cancel: () => { delete document.body.dataset.preview; },
      });
      synth.addEventListener("ready", () => {
        voices.push({ localService: true, lang: "zh-Hant-TW", name: "測試聲音" });
        synth.dispatchEvent(new Event("voiceschanged"));
      });
      Object.defineProperty(window, "speechSynthesis", { value: synth });
      Object.defineProperty(window, "SpeechSynthesisUtterance", {
        value: class { constructor(public text: string) {} },
      });
    });
    const calls: string[] = [];
    let release!: () => void;
    const waitForFocusCheck = new Promise<void>(resolve => { release = resolve; });
    await page.route("**/v1/desktop/voice/install", async route => {
      const request = route.request();
      expect(request.postData()).toBeNull();
      expect(request.headers()["x-graphvoice-voice"]).toBe("1");
      calls.push(request.method());
      await waitForFocusCheck;
      if (scenario === "windows") {
        const [status, code] = calls.length === 1 ? [409, "VOICE_CANCELLED"] as const
          : calls.length === 2 ? [504, "VOICE_TIMEOUT"] as const : [429, "VOICE_PENDING"] as const;
        await route.fulfill({ status, json: { error: { code } } });
      } else {
        await route.fulfill({ json: "settings_opened" });
      }
    });
    await page.goto("/");
    const check = page.getByRole("region", { name: "台灣中文語音檢查" });
    await expect(check).toBeVisible();
    if (scenario === "preview") {
      await page.evaluate(() => speechSynthesis.dispatchEvent(new Event("ready")));
      await expect(check).toContainText("測試聲音");
      await check.getByRole("button", { name: "試聽" }).press("Enter");
      await expect(page.locator("body")).toHaveAttribute("data-preview", /測試聲音.*負二點五/);
      await check.getByRole("button", { name: "停止試聽" }).click();
      await expect(page.locator("body")).not.toHaveAttribute("data-preview");
    } else {
      await expect(check).toContainText("未找到");
      if (scenario === "linux") {
        await expect(check).toContainText("螢幕閱讀器");
        await expect(check.getByRole("button")).toHaveCount(0);
      } else {
        const windows = scenario === "windows";
        const action = check.getByRole("button", { name: windows ? "安裝台灣中文語音" : "開啟系統語音設定" });
        await action.press("Enter");
        try {
          await expect(action).toHaveAttribute("aria-disabled", "true");
          await expect(action).toBeFocused();
          await page.keyboard.press("Enter");
        } finally {
          release();
        }
        await expect(check).toContainText(windows ? "已取消" : "已要求開啟");
        await expect(action).toBeFocused();
        if (windows) {
          for (const status of [504, 429]) {
            const response = page.waitForResponse(r => r.url().endsWith("/v1/desktop/voice/install") && r.status() === status);
            await action.press("Enter");
            await response;
            await expect(action).toHaveAttribute("aria-disabled", "false");
            await expect(check).toContainText("可能仍在安裝");
          }
        }
      }
    }
    expect(calls).toEqual(scenario === "windows" ? ["POST", "POST", "POST"] : scenario === "macos" ? ["POST"] : []);
    await page.getByRole("button", { name: skip }).click();
    await expect(page.locator("#page-title")).toBeFocused();
  });
}
