import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import AxeBuilder from "@axe-core/playwright";
import { expect, test, type Page } from "@playwright/test";
import { LESSONS } from "../app/touch/lessons";
import { toSheet, type SheetPoint } from "../lib/lesson";

const lesson = LESSONS[0];
const goal = toSheet(lesson, lesson.goal.x, lesson.goal.y);
const onA = (x: number) => toSheet(lesson, x, lesson.lines[0].m * x + lesson.lines[0].b);

test.beforeEach(async ({ page }) => {
  // Records speech instead of playing it, with one local Chinese voice available.
  await page.addInitScript(() => {
    const spoken: string[] = [];
    const voice = { name: "test", lang: "zh-TW", localService: true, default: true, voiceURI: "test" };
    Object.defineProperty(window, "spoken", { value: spoken });
    Object.defineProperty(window, "SpeechSynthesisUtterance", { value: class { constructor(public text: string) {} } });
    Object.defineProperty(window, "speechSynthesis", {
      value: { speaking: false, getVoices: () => [voice], cancel() {}, speak: (line: { text: string }) => spoken.push(line.text) },
    });
  });
  await page.goto("/touch");
});

async function screen(page: Page, at: SheetPoint) {
  return page.locator("svg[role=application]").evaluate((svg, point) => {
    const { x, y } = new DOMPoint(point.x, point.y).matrixTransform((svg as SVGSVGElement).getScreenCTM()!);
    return { x, y };
  }, at);
}
async function slide(page: Page, at: SheetPoint) {
  const { x, y } = await screen(page, at);
  await page.mouse.move(x, y, { steps: 12 });
}
const byTouch = (page: Page) => page.getByRole("button", { name: "沒有鏡頭，用觸控練習" }).click();
const spoken = (page: Page) => page.evaluate(() => (window as unknown as { spoken: string[] }).spoken);

test("走偏時換教法，答錯時不說答案，下一題記得有效的教法", async ({ page }) => {
  await byTouch(page);
  const teacher = page.getByRole("complementary", { name: "老師看的" });
  await expect(teacher.locator("[aria-current=step]")).toContainText("安靜觀察");

  await slide(page, onA(0));
  await page.mouse.down();
  await slide(page, onA(1));
  await slide(page, { x: onA(1.5).x, y: onA(1.5).y + 32 });
  await expect(teacher.locator("[aria-current=step]")).toContainText("方向音", { timeout: 8000 });
  await page.screenshot({ path: test.info().outputPath("tone.png") });

  await slide(page, onA(1.5));
  await page.waitForTimeout(1000);
  await page.mouse.up();
  await page.getByRole("button", { name: "我找到了" }).click();
  await expect(page.getByText("這裡還不是交會的地方。").first()).toBeVisible();
  await expect(teacher.getByText("確認的位置不對").first()).toBeVisible();
  const lines = (await spoken(page)).join("");
  expect(lines).not.toMatch(/[0-9]|y\s*=|就在這|快到了/);

  await slide(page, goal);
  await page.mouse.down();
  await slide(page, { x: goal.x + 1, y: goal.y });
  await page.waitForTimeout(1000);
  await page.mouse.up();
  for (let i = 0; i < 4 && !await page.getByRole("button", { name: "我找到了" }).isVisible(); i++) {
    await page.locator("[class*=controls] button").first().click();
  }
  await page.getByRole("button", { name: "我找到了" }).click();
  await expect(page.getByRole("heading", { name: "這次的練習紀錄" })).toBeVisible();
  await expect(teacher).toContainText("次提示後找到");
  await expect(page.getByRole("button", { name: "下一題" })).toBeFocused();
  await page.screenshot({ path: test.info().outputPath("done.png") });

  // The next question starts from what worked here; a new learner starts clean.
  await page.getByRole("button", { name: "下一題" }).click();
  await expect(teacher).toContainText("記得這位學生前面的練習");
  const next = LESSONS[1], end = toSheet(next, 1, next.lines[0].m + next.lines[0].b);
  await slide(page, end);
  await page.mouse.down();
  await slide(page, { x: end.x + 4, y: end.y - 34 });
  await expect(teacher.getByText("方向音先前對這位學生有效。")).toBeVisible({ timeout: 8000 });
  await page.screenshot({ path: test.info().outputPath("memory.png") });
  await page.mouse.up();
  await page.getByRole("button", { name: "停止" }).click();
  await page.getByRole("button", { name: "換一位學生" }).click();
  await byTouch(page);
  await expect(teacher).not.toContainText("記得這位學生");
});

test("語音清單較晚載入時，開場提示仍會念出來", async ({ page }) => {
  await page.addInitScript(() => {
    const list = speechSynthesis.getVoices();
    let loaded = false;
    let notify = () => {};
    speechSynthesis.getVoices = () => loaded ? list : [];
    speechSynthesis.addEventListener = ((_: string, run: () => void) => { notify = run; }) as typeof speechSynthesis.addEventListener;
    Object.assign(window, { loadVoices: () => { loaded = true; notify(); } });
  });
  await page.reload();
  await byTouch(page);
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true");
  expect(await spoken(page)).toEqual([]);
  await page.evaluate(() => (window as unknown as { loadVoices(): void }).loadVoices());
  await expect.poll(async () => (await spoken(page)).length).toBe(1);
  await expect(page.getByText("沒有繁體中文語音")).toHaveCount(0);
});

test("蓋住圖，只用鍵盤也能完成", async ({ page }) => {
  await page.getByLabel("蓋住圖，只靠聲音和觸覺").check();
  await byTouch(page);
  const board = page.getByRole("application");
  await expect(board).toBeFocused();
  await expect(board).toHaveAttribute("data-covered", "true");
  const start = { x: 42, y: 98 };
  for (let x = start.x; x < goal.x; x += 10) await page.keyboard.press("Shift+ArrowRight");
  for (let y = start.y; y > goal.y + 2; y -= 2) await page.keyboard.press("ArrowUp");
  await page.waitForTimeout(1000);
  await page.keyboard.press("Enter");
  await expect(page.getByText("沒有用提示，自己找到了")).toBeVisible();
  await expect(board).not.toHaveAttribute("data-covered", "true");
});

test("畫面不洩漏答案，也通過無障礙檢查", async ({ page }) => {
  await byTouch(page);
  // What a learner can read or hear: visible text plus accessible names.
  const words = await page.locator("main").evaluate(main =>
    [main.textContent, ...[...main.querySelectorAll("[aria-label]")].map(item => item.getAttribute("aria-label"))].join("\n"));
  expect(words).not.toMatch(/y\s*=|交點[是在]|[(（]\s*3\s*[,，]\s*2\s*[)）]/);
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(item => item.id)).toEqual([]);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(page.getByRole("application")).toHaveCount(1);
  await page.screenshot({ path: test.info().outputPath("phone.png") });
  await page.getByRole("complementary", { name: "老師看的" }).scrollIntoViewIfNeeded();
  await page.screenshot({ path: test.info().outputPath("phone-teacher.png") });
});

const chart = { name: "graph.png", mimeType: "image/png", buffer: readFileSync(resolve(__dirname, "../../video/film/assets/img/crossing.png")) };
const reply = (page: Page, path: string, json: unknown, status = 200) =>
  page.route(`**/v1/touch/${path}`, route => route.fulfill({ status, json, headers: { "access-control-allow-origin": "*" } }));

test("老師上傳的圖核對過後可以直接練習和列印", async ({ page }) => {
  const own = { ...LESSONS[2], id: "own", lines: [{ ...LESSONS[2].lines[0], name: "甲店" }, { ...LESSONS[2].lines[1], name: "乙店" }] };
  await reply(page, "read", { status: "ready", lesson: own, sheet_svg: "<svg xmlns='http://www.w3.org/2000/svg'/>", problems: [] });
  await page.getByLabel("上傳函數圖").setInputFiles(chart);
  await expect(page.getByText("圖已核對，可以開始練習。")).toBeVisible();
  await expect(page.getByLabel("題目")).toHaveValue(String(LESSONS.length));
  await expect(page.getByRole("link", { name: "列印凸線圖" })).toHaveAttribute("href", /^blob:/);
  await byTouch(page);
  await expect(page.getByRole("application")).toContainText("甲店");
});

test("圖有疑問時不出題，圈出要老師看的地方", async ({ page }) => {
  await reply(page, "read", { status: "ready", lesson: LESSONS[1], problems: [] });
  await page.getByLabel("上傳函數圖").setInputFiles(chart);
  await expect(page.getByText("圖已核對，可以開始練習。")).toBeVisible();
  await page.unroute("**/v1/touch/read");
  await reply(page, "read", { status: "needs_teacher", problems: [
    { code: "TICK_VALUE_CONFLICT", message: "刻度數字有兩種讀法。", box: { left: 40, top: 40, right: 120, bottom: 90 } },
    { code: "NOT_TWO_LINES", message: "圖上不是剛好兩條直線。" },
  ] });
  await page.getByLabel("上傳函數圖").setInputFiles(chart);
  await expect(page.getByRole("heading", { name: "這張圖還不能出題" })).toBeVisible();
  await expect.poll(() => page.getByAltText("剛上傳的圖").evaluate(image => (image as HTMLImageElement).naturalWidth)).toBe(880);
  await expect(page.getByRole("listitem").filter({ hasText: "刻度數字有兩種讀法。" })).toBeVisible();
  // Nothing from the accepted picture before it may suggest this one is fine too.
  await expect(page.getByRole("alert").filter({ hasText: "這張圖還不能出題" })).toContainText("刻度數字有兩種讀法。");
  await expect(page.getByText("圖已核對")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "開始練習" })).toHaveCount(0);
  await page.screenshot({ path: test.info().outputPath("doubt.png") });
  const { violations } = await new AxeBuilder({ page }).analyze();
  expect(violations.map(item => item.id)).toEqual([]);
  await page.getByRole("button", { name: "回到練習" }).click();
  await expect(page.getByRole("application")).toBeVisible();
  await expect(page.getByRole("button", { name: "開始練習" })).toBeEnabled();
});

test("繩子圖板讀不出來時說明原因，原本的題目不變", async ({ page }) => {
  await reply(page, "board", { error: { code: "ROPE_NOT_FOUND", message: "找不到兩條繩子，請重拍。", request_id: "x", retryable: false } }, 422);
  const sent = page.waitForRequest(/touch\/board$/);
  await page.getByLabel("題目").selectOption("2");
  await page.getByLabel("拍繩子圖板").setInputFiles(chart);
  // The numbers printed on the blank board count, not those of the question on screen.
  expect((await sent).postDataBuffer()!.toString("latin1")).toMatch(/x_axis[^{]*\{"min":0,"max":6,"tick":1\}[^]*y_axis[^{]*\{"min":0,"max":4,"tick":1\}/);
  await expect(page.getByText("找不到兩條繩子，請重拍。")).toBeVisible();
  await expect(page.getByLabel("題目")).toHaveValue("2");
  await expect(page.getByRole("link", { name: "列印空白圖板" })).toHaveAttribute("href", "/sheets/board.svg");
});

test("讀圖中不能開始舊題目，取消後不會被晚到的結果換題", async ({ page }) => {
  let answer = () => {};
  const waiting = new Promise<void>(done => { answer = done; });
  await page.route("**/v1/touch/read", async route => {
    await waiting;
    await route.fulfill({ json: { status: "ready", lesson: LESSONS[1], problems: [] }, headers: { "access-control-allow-origin": "*" } }).catch(() => {});
  });
  await page.getByLabel("上傳函數圖").setInputFiles(chart);
  await expect(page.getByText("正在讀圖，請稍等。")).toBeVisible();
  for (const name of ["開始練習", "沒有鏡頭，用觸控練習"]) await expect(page.getByRole("button", { name })).toBeDisabled();
  await expect(page.getByLabel("題目")).toBeDisabled();
  await page.getByRole("button", { name: "取消讀圖" }).click();
  await byTouch(page);
  answer();
  await page.waitForTimeout(500);
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true");
  await expect(page.getByLabel("題目")).toHaveValue("0");
});

// A moving picture stands in for the camera, so the test can see whether it was switched off.
const fakeCamera = (page: Page) => page.addInitScript(() => {
  const canvas = document.createElement("canvas");
  canvas.width = 640;
  canvas.height = 360;
  const paint = canvas.getContext("2d")!;
  setInterval(() => { if ((window as unknown as { frozen?: boolean }).frozen) return; paint.fillStyle = `rgb(${Date.now() % 255} 90 90)`; paint.fillRect(0, 0, 640, 360); }, 50);
  const tracks: MediaStreamTrack[] = [];
  Object.assign(window, { tracks });
  navigator.mediaDevices.getUserMedia = async () => {
    const stream = canvas.captureStream(20);
    tracks.push(...stream.getTracks());
    return stream;
  };
});
const cameras = (page: Page) => page.evaluate(() => (window as unknown as { tracks: MediaStreamTrack[] }).tracks.map(track => track.readyState));

test("沒有鏡頭時自動改用觸控，練習不中斷", async ({ page }) => {
  await page.addInitScript(() => { navigator.mediaDevices.getUserMedia = () => Promise.reject(new DOMException("", "NotFoundError")); });
  await page.reload();
  await page.getByRole("button", { name: "開始練習" }).click();
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true");
  await expect.poll(async () => (await spoken(page)).at(-1)).toContain("鏡頭無法使用，改用觸控");
  await expect(page.getByLabel("鏡頭畫面")).toBeHidden();
});

test("手指模型載入失敗時關掉鏡頭，改用觸控", async ({ page }) => {
  await fakeCamera(page);
  await page.route("**/mediapipe/**", route => route.abort());
  await page.reload();
  await page.getByRole("button", { name: "開始練習" }).click();
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true", { timeout: 15_000 });
  expect(await cameras(page)).toEqual(["ended"]);
});

test("鏡頭畫面停住時重開一次，還是不行就改用觸控", async ({ page }) => {
  await fakeCamera(page);
  await page.reload();
  await page.getByRole("button", { name: "開始練習" }).click();
  await expect(page.getByText("請把整張圖放進畫面")).toBeVisible({ timeout: 20_000 });
  await page.evaluate(() => { Object.assign(window, { frozen: true }); });
  await expect.poll(async () => (await spoken(page)).join(), { timeout: 8000 }).toContain("鏡頭畫面停住了，正在重開");
  await expect.poll(() => cameras(page)).toEqual(["ended", "live"]);
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true", { timeout: 15_000 });
  expect((await spoken(page)).at(-1)).toContain("改用觸控");
  expect(await cameras(page)).toEqual(["ended", "ended"]);
});

test("鏡頭處理太慢時改用觸控，不讓學生按了確認卻一直無法判斷", async ({ page }) => {
  await fakeCamera(page);
  await page.reload();
  await page.getByRole("button", { name: "開始練習" }).click();
  await expect(page.getByText("請把整張圖放進畫面")).toBeVisible({ timeout: 20_000 });
  // About one new picture a second.
  await page.evaluate(() => {
    Object.assign(window, { frozen: true });
    setInterval(() => { Object.assign(window, { frozen: false }); setTimeout(() => Object.assign(window, { frozen: true }), 55); }, 1000);
  });
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true", { timeout: 20_000 });
  expect((await spoken(page)).at(-1)).toContain("這台裝置處理鏡頭太慢，改用觸控");
  expect(await cameras(page)).toEqual(["ended"]);
});

test("停止練習或離開頁面就關掉鏡頭", async ({ page }) => {
  await fakeCamera(page);
  await page.reload();
  await page.getByRole("button", { name: "開始練習" }).click();
  await expect(page.getByLabel("鏡頭畫面")).toBeVisible();
  await expect(page.getByText("請把整張圖放進畫面")).toBeVisible({ timeout: 20_000 });
  // Nobody can read the status aloud for a learner who practises alone.
  await expect.poll(async () => (await spoken(page)).at(-1), { timeout: 12_000 }).toContain("鏡頭還沒看到整張圖");
  await page.getByRole("button", { name: "停止" }).click();
  expect(await cameras(page)).toEqual(["ended"]);
  await page.getByRole("button", { name: "開始練習" }).click();
  await expect.poll(() => cameras(page)).toEqual(["ended", "live"]);
  await page.getByRole("link", { name: "GraphVoice" }).click();
  await expect(page).not.toHaveURL(/touch/);
  expect(await cameras(page)).toEqual(["ended", "ended"]);
  // Next keeps the page alive in the background; coming back must not show a practice that is no longer running.
  await page.goBack();
  await expect(page.getByRole("button", { name: "開始練習" })).toBeVisible();
});
