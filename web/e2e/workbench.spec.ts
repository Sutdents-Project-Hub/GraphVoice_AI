import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

const apiBase = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100";

test("首頁可鍵盤操作，axe 未發現嚴重或重大問題", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "讓圖表，說得清楚" })).toBeVisible();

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
        headers: { "Access-Control-Allow-Origin": new URL(page.url()).origin },
        body: JSON.stringify({ error: { code: "PROVIDER_UNAVAILABLE", message: "測試中的暫時中斷", request_id: "e2e", retryable: true } }),
      });
    } else await route.continue();
  });
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("heading", { name: "你想知道什麼？" })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: "清除圖表與相關資料" }).click();
  await page.getByRole("button", { name: "清除所有資料" }).click();

  await expect(page.getByRole("heading", { name: "選擇一張座標圖" })).toBeVisible();
  expect(deleteWasInterrupted).toBe(true);
  await expect(page.locator(".error-banner")).toContainText("暫存可能會在保存時間到期後自動清除");
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toHaveCount(0);
  await expect(page.getByRole("textbox", { name: "輸入問題" })).toHaveCount(0);
});

test("縮放後的原圖點選可填入原始像素並保留教師核對稽核", async ({ page, request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；需使用真實場景提交教師校正。");
  await page.setViewportSize({ width: 1003, height: 860 });
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toBeVisible({ timeout: 30_000 });
  await page.getByRole("button", { name: /開啟教師核對模式/ }).click();
  const image = page.locator(".graph-media img");
  const box = await page.locator(".graph-pick-surface").boundingBox();
  const imageSize = await image.evaluate((element) => ({ width: (element as HTMLImageElement).naturalWidth, height: (element as HTMLImageElement).naturalHeight }));
  const originalLeft = await page.getByRole("spinbutton", { name: "左" }).inputValue();
  const originalTop = await page.getByRole("spinbutton", { name: "上" }).inputValue();
  await page.locator(".graph-pick-surface").focus();
  await page.locator(".graph-pick-surface").press("Enter");
  await expect(page.getByRole("spinbutton", { name: "左" })).toBeFocused();
  await expect(page.getByRole("spinbutton", { name: "左" })).toHaveValue(originalLeft);
  expect(box).not.toBeNull();
  const clickX = Math.floor((box?.width ?? 0) * 0.217);
  const clickY = Math.floor((box?.height ?? 0) * 0.247);
  await page.locator(".graph-pick-surface").evaluate((element) => element.addEventListener("click", (event) => {
    const pointer = event as MouseEvent;
    document.documentElement.dataset.graphPickEvent = `${pointer.clientX},${pointer.clientY}`;
  }, { once: true }));
  await page.locator(".graph-pick-surface").click({ position: { x: clickX, y: clickY } });
  const expectedFrame = await page.evaluate((size) => {
    const imageElement = document.querySelector(".graph-media img") as HTMLImageElement;
    const [clientX, clientY] = (document.documentElement.dataset.graphPickEvent ?? "").split(",").map(Number);
    const rect = imageElement.getBoundingClientRect();
    return { left: Math.round(((clientX - rect.left) / rect.width) * size.width), top: Math.round(((clientY - rect.top) / rect.height) * size.height) };
  }, imageSize);
  await expect(page.getByRole("spinbutton", { name: "左" })).toHaveValue(String(expectedFrame.left));
  await expect(page.getByRole("spinbutton", { name: "上" })).toHaveValue(String(expectedFrame.top));

  const xPixel = page.getByLabel("x 軸刻度第 1 點像素位置");
  const originalXPixel = await xPixel.inputValue();
  await page.getByLabel("目前標定目標").selectOption("x-tick-0");
  const tickClickX = Math.floor((box?.width ?? 0) * 0.413);
  const tickClickY = Math.floor((box?.height ?? 0) * 0.86);
  await page.locator(".graph-pick-surface").evaluate((element) => element.addEventListener("click", (event) => {
    const pointer = event as MouseEvent;
    document.documentElement.dataset.graphPickEvent = `${pointer.clientX},${pointer.clientY}`;
  }, { once: true }));
  await page.locator(".graph-pick-surface").click({ position: { x: tickClickX, y: tickClickY } });
  const expectedTick = await page.evaluate((width) => {
    const imageElement = document.querySelector(".graph-media img") as HTMLImageElement;
    const clientX = Number((document.documentElement.dataset.graphPickEvent ?? "0,0").split(",")[0]);
    const rect = imageElement.getBoundingClientRect();
    return Math.round(((clientX - rect.left) / rect.width) * width * 100) / 100;
  }, imageSize.width);
  await expect(xPixel).toHaveValue(String(expectedTick));
  await page.getByRole("spinbutton", { name: "左" }).fill(originalLeft);
  await page.getByRole("spinbutton", { name: "上" }).fill(originalTop);
  await xPixel.fill(originalXPixel);
  await page.getByLabel("核對原因").fill("依原圖重新確認並記錄點圖標定流程。");
  await page.getByLabel(/確認送出教師校正/).check();
  await page.getByRole("button", { name: "送出並重新驗證" }).click();
  await expect(page.locator(".mode-tag")).toHaveText("教師核對模式", { timeout: 30_000 });
  await page.getByRole("button", { name: "展開證據" }).click();
  await expect(page.getByRole("heading", { name: "教師核對稽核" })).toBeVisible();
  await expect(page.getByText("依原圖重新確認並記錄點圖標定流程。").first()).toBeVisible();
});

test("沿 x 軸使用後端比較結果，音調預設關閉且與朗讀互斥", async ({ page, request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；此案例不使用假數學回應。");
  const capabilities = await (await request.get(`${apiBase}/v1/capabilities`)).json() as { speech?: string };
  if (capabilities.speech === "browser") {
    // 容器或非 macOS 後端沒有系統朗讀，答案改由瀏覽器本機語音播放。這裡替換瀏覽器語音 API，
    // 只檢查工作台選用本機繁中語音、開始朗讀及與音調互斥；數學結果仍來自 live backend。
    await page.addInitScript(() => {
      const holder = window as Window & { __gvAudioState?: { media: number } };
      class TestUtterance {
        text: string; voice: unknown = null; lang = ""; onend: (() => void) | null = null; onerror: (() => void) | null = null;
        constructor(text: string) { this.text = text; }
      }
      const voice = { name: "Test zh-TW", lang: "zh-TW", localService: true, default: true, voiceURI: "test" };
      const synth = {
        speaking: false,
        getVoices: () => [voice],
        speak: () => { synth.speaking = true; if (holder.__gvAudioState) holder.__gvAudioState.media = 1; },
        cancel: () => { synth.speaking = false; if (holder.__gvAudioState) holder.__gvAudioState.media = 0; },
        addEventListener: () => undefined,
        removeEventListener: () => undefined,
      };
      Object.defineProperty(window, "speechSynthesis", { configurable: true, value: synth });
      Object.defineProperty(window, "SpeechSynthesisUtterance", { configurable: true, value: TestUtterance });
    });
  }
  await page.addInitScript(() => {
    const state = { media: 0, oscillators: 0 };
    (window as Window & { __gvAudioState?: typeof state }).__gvAudioState = state;
    const mediaPlay = HTMLMediaElement.prototype.play;
    const mediaPause = HTMLMediaElement.prototype.pause;
    const activeMedia = new WeakSet<HTMLMediaElement>();
    HTMLMediaElement.prototype.play = function (...args) {
      if (!activeMedia.has(this)) { activeMedia.add(this); state.media += 1; }
      this.addEventListener("ended", () => { if (activeMedia.delete(this)) state.media -= 1; }, { once: true });
      return mediaPlay.apply(this, args);
    };
    HTMLMediaElement.prototype.pause = function (...args) {
      if (activeMedia.delete(this)) state.media -= 1;
      return mediaPause.apply(this, args);
    };
    const oscillatorStart = OscillatorNode.prototype.start;
    const oscillatorStop = OscillatorNode.prototype.stop;
    const activeOscillators = new WeakSet<OscillatorNode>();
    OscillatorNode.prototype.start = function (...args) {
      activeOscillators.add(this); state.oscillators += 1;
      this.addEventListener("ended", () => { if (activeOscillators.delete(this)) state.oscillators -= 1; }, { once: true });
      return oscillatorStart.apply(this, args);
    };
    OscillatorNode.prototype.stop = function (...args) {
      const result = oscillatorStop.apply(this, args);
      return result;
    };
  });
  await page.goto("/");
  await page.getByRole("button", { name: /相交的兩條直線/ }).click();
  await expect(page.getByRole("heading", { name: /相交的兩條直線/ })).toBeVisible({ timeout: 30_000 });
  await expect(page.getByLabel("啟用雙音提示（預設關閉）")).not.toBeChecked();
  await page.getByRole("button", { name: "x = 2 時，哪條線比較高？差多少？" }).click();
  await page.getByRole("button", { name: /送出問題/ }).click();
  const comparison = page.locator(".answer-card").last();
  await expect(comparison).toContainText(/相差|較高|比較/ , { timeout: 30_000 });
  await expect(comparison.locator(".comparison-view")).toBeVisible();
  await expect(page.locator(".overlay-result")).toHaveCount(2);
  await expect(page.getByRole("group", { name: "圖表證據圖層" })).toBeVisible();
  await page.getByLabel("最新答案與敏感度範圍").uncheck();
  await expect(page.locator(".overlay-result")).toHaveCount(0);
  await page.getByLabel("最新答案與敏感度範圍").check();
  await expect(page.locator(".overlay-result")).toHaveCount(2);

  const speech = comparison.getByRole("button", { name: /朗讀答案/ });
  await speech.click();
  await expect.poll(() => page.evaluate(() => (window as Window & { __gvAudioState?: { media: number } }).__gvAudioState?.media ?? 0), { timeout: 10_000 }).toBeGreaterThan(0);
  await page.getByLabel("啟用雙音提示（預設關閉）").check();
  await expect.poll(() => page.evaluate(() => (window as Window & { __gvAudioState?: { media: number } }).__gvAudioState?.media ?? 0)).toBe(0);
  await page.getByLabel("沿 x 軸探索位置").focus();
  await page.getByLabel("沿 x 軸探索位置").press("ArrowRight");
  await expect(page.locator(".exploration-readout")).toContainText(/線|x|y|交點|範圍/ , { timeout: 30_000 });
  await expect.poll(() => page.evaluate(() => (window as Window & { __gvAudioState?: { oscillators: number } }).__gvAudioState?.oscillators ?? 0)).toBeGreaterThan(0);
  await expect.poll(() => page.evaluate(() => (window as Window & { __gvAudioState?: { media: number } }).__gvAudioState?.media ?? 0)).toBe(0);
  await page.getByRole("button", { name: "停止音調提示並關閉" }).click();
  await expect(page.getByLabel("啟用雙音提示（預設關閉）")).not.toBeChecked();
  await expect.poll(() => page.evaluate(() => (window as Window & { __gvAudioState?: { oscillators: number } }).__gvAudioState?.oscillators ?? 0)).toBe(0);

  await page.getByRole("button", { name: "哪條線比較陡？" }).click();
  await page.getByRole("button", { name: /送出問題/ }).click();
  const slopeAnswer = page.locator(".answer-card").last();
  await expect(slopeAnswer.locator(".comparison-view h5")).toContainText("斜率", { timeout: 30_000 });
  await page.getByRole("button", { name: "線 A 與 y 軸的交點在哪裡？" }).click();
  await page.getByRole("button", { name: /送出問題/ }).click();
  await expect(page.locator(".answer-card").last()).toContainText(/y 軸|交點/, { timeout: 30_000 });
});

test("評測證據可展開讀取，320px 無水平溢出且 axe 無嚴重問題", async ({ page, request }) => {
  const service = await request.get(`${apiBase}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動；評測摘要需讀取 live endpoint。");
  await page.setViewportSize({ width: 320, height: 820 });
  await page.goto("/");
  await page.getByRole("button", { name: "載入評測證據" }).click();
  await expect(page.getByRole("heading", { name: "封存評測與消融證據" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "holdout-20261127-v1" })).toBeVisible({ timeout: 30_000 });
  const comparison = page.locator(".evaluation-highlights").filter({ hasText: "2.5.1 和 2.6.1" });
  await expect(comparison).toContainText("69 / 120 到 78 / 120");
  await expect(comparison).toContainText("錯答 0 題，未答 42 題");
  await expect(comparison).toContainText("安全拒答 12 / 12");
  await expect(page.getByText("未執行", { exact: true }).first()).toBeVisible();
  const dimensions = await page.evaluate(() => ({ scrollWidth: document.documentElement.scrollWidth, clientWidth: document.documentElement.clientWidth }));
  expect(dimensions.scrollWidth).toBeLessThanOrEqual(dimensions.clientWidth);
  const accessibility = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"]).analyze();
  const severe = accessibility.violations.filter((violation) => ["critical", "serious"].includes(violation.impact ?? ""));
  expect(severe, JSON.stringify(severe, null, 2)).toEqual([]);
});
