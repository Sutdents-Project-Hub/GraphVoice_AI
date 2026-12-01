// 錄製作品影片的實機操作段落。
// - 連線本機正式版工作台（web 3215、backend 8100，backend 需有本機 Whisper 才能示範語音轉寫）。
// - 以 CDP screencast 取得 2 倍解析度畫面，記錄每張畫面的時間，之後由 encode.sh 轉成固定 30 fps 影片。
// - 頁面上加一個看得見的游標與點擊漣漪；麥克風輸入改為播放 docs/delivery/video-kit/audio 的模擬使用者音檔，
//   其餘流程（錄音、Whisper 轉寫、提問、計算、朗讀）都走真實系統。
// - 每個動作的時間與游標座標寫進 out/events.json，剪輯時用來做鏡頭跟隨、點擊與打字音效。
// 用法：node video/capture/record.mjs（在 repo 根目錄）
import { createRequire } from "node:module";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../..");
const require = createRequire(join(repo, "web/package.json"));
const { chromium } = require("@playwright/test");

const OUT = join(here, "out");
const FRAMES = join(OUT, "frames");
rmSync(OUT, { recursive: true, force: true });
mkdirSync(FRAMES, { recursive: true });

const AUDIO = join(repo, "docs/delivery/video-kit/audio");
const clips = {
  intersection: readFileSync(join(AUDIO, "01-使用者-intersection.wav")).toString("base64"),
  another: readFileSync(join(AUDIO, "03-使用者-read_y.wav")).toString("base64"),
};

// 3200×1800 視窗、頁面 zoom 2：版面等同 1600×900，畫面是 2 倍解析度（screencast 只輸出 CSS 像素）。
const W = 3200;
const H = 1800;
const events = [];
let t0 = 0;
const now = () => (Date.now() - t0) / 1000;
const log = (type, data = {}) => events.push({ type, t: Number(now().toFixed(3)), ...data });

const browser = await chromium.launch({ channel: "chrome", args: ["--autoplay-policy=no-user-gesture-required"] });
const context = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1 });
await context.addInitScript(({ clips }) => {
  // 模擬麥克風：getUserMedia 回傳播放指定音檔的音訊串流。
  window.__clips = clips;
  window.__clipName = "intersection";
  navigator.mediaDevices.getUserMedia = async () => {
    const ctx = new AudioContext();
    const bytes = Uint8Array.from(atob(window.__clips[window.__clipName]), (c) => c.charCodeAt(0));
    const buffer = await ctx.decodeAudioData(bytes.buffer);
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    const dest = ctx.createMediaStreamDestination();
    source.connect(dest);
    source.start(ctx.currentTime + 0.25);
    window.__clipStartedAt = Date.now() + 250;
    window.__clipSeconds = buffer.duration;
    return dest.stream;
  };
  // 看得見的游標與點擊漣漪
  const install = () => {
    if (document.getElementById("__cursor")) return;
    const style = document.createElement("style");
    style.textContent = `
      #__cursor{position:fixed;left:0;top:0;width:30px;height:30px;z-index:2147483647;pointer-events:none;transform:translate(-4px,-3px);transition:none}
      .__ripple{position:fixed;width:16px;height:16px;margin:-8px 0 0 -8px;border-radius:50%;border:3px solid #2443B8;z-index:2147483646;pointer-events:none;animation:__rip .55s ease-out forwards}
      @keyframes __rip{from{transform:scale(.4);opacity:.95}to{transform:scale(3.2);opacity:0}}`;
    document.head.appendChild(style);
    const cursor = document.createElement("div");
    cursor.id = "__cursor";
    cursor.innerHTML = `<svg viewBox="0 0 30 30" width="30" height="30"><path d="M4 3 L4 24 L9.5 18.8 L13.2 27 L17 25.3 L13.4 17.3 L21 17.3 Z" fill="#141A2E" stroke="#fff" stroke-width="2" stroke-linejoin="round"/></svg>`;
    cursor.style.left = "-100px";
    document.body.appendChild(cursor);
    document.addEventListener("mousemove", (e) => { const z = Number(document.documentElement.style.zoom || 1); cursor.style.left = `${e.clientX / z}px`; cursor.style.top = `${e.clientY / z}px`; }, true);
    document.addEventListener("mousedown", (e) => {
      const r = document.createElement("div");
      r.className = "__ripple"; const z = Number(document.documentElement.style.zoom || 1); r.style.left = `${e.clientX / z}px`; r.style.top = `${e.clientY / z}px`;
      document.body.appendChild(r); setTimeout(() => r.remove(), 600);
    }, true);
  };
  document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.zoom = "2"; install(); });
}, { clips });

const page = await context.newPage();
await page.goto("http://127.0.0.1:3215/");
await page.getByRole("button", { name: /相交的兩條直線/ }).waitFor();
await page.waitForTimeout(800);

// 開始 screencast
const cdp = await context.newCDPSession(page);
const frames = [];
cdp.on("Page.screencastFrame", async ({ data, metadata, sessionId }) => {
  const index = frames.length;
  const file = `f${String(index).padStart(6, "0")}.jpg`;
  writeFileSync(join(FRAMES, file), Buffer.from(data, "base64"));
  frames.push({ file, ts: metadata.timestamp });
  await cdp.send("Page.screencastFrameAck", { sessionId }).catch(() => {});
});
t0 = Date.now();
await cdp.send("Page.startScreencast", { format: "jpeg", quality: 92, maxWidth: W, maxHeight: H, everyNthFrame: 1 });
// 讓靜止畫面也持續有 frame：每 100ms 輕微重繪一個隱形元素
await page.evaluate(() => {
  const tick = document.createElement("div");
  tick.style.cssText = "position:fixed;right:0;bottom:0;width:1px;height:1px;opacity:.01;pointer-events:none";
  document.body.appendChild(tick);
  setInterval(() => { tick.style.background = tick.style.background === "rgb(0, 0, 0)" ? "rgb(1, 1, 1)" : "rgb(0, 0, 0)"; }, 33);
});

let cursor = { x: W * 0.72, y: H * 0.62 };
await page.mouse.move(cursor.x, cursor.y);
const ease = (p) => (p < 0.5 ? 4 * p * p * p : 1 - Math.pow(-2 * p + 2, 3) / 2);
async function moveTo(x, y, ms = 650) {
  const from = { ...cursor };
  const steps = Math.max(8, Math.round(ms / 16));
  log("move", { from, to: { x, y }, dur: ms / 1000 });
  for (let i = 1; i <= steps; i++) {
    const p = ease(i / steps);
    await page.mouse.move(from.x + (x - from.x) * p, from.y + (y - from.y) * p);
    await page.waitForTimeout(ms / steps);
  }
  cursor = { x, y };
}
async function center(locator) {
  await locator.scrollIntoViewIfNeeded();
  const box = await locator.boundingBox();
  return { x: box.x + box.width / 2, y: box.y + box.height / 2, box };
}
async function click(locator, label, ms = 650) {
  const { x, y, box } = await center(locator);
  await moveTo(x, y, ms);
  await page.waitForTimeout(120);
  log("click", { x, y, label, box });
  await page.mouse.down();
  await page.waitForTimeout(70);
  await page.mouse.up();
}
async function scrollTo(locator, offset = 120, label = "") {
  const y = await locator.evaluate((el, off) => el.getBoundingClientRect().top + window.scrollY - off, offset);
  log("scroll", { label, to: y });
  await page.evaluate((top) => window.scrollTo({ top, behavior: "smooth" }), y);
  await page.waitForTimeout(950);
}
async function typeText(text, label) {
  log("typeStart", { label, chars: [...text].length });
  for (const ch of text) {
    await page.keyboard.insertText(ch);
    log("key", {});
    await page.waitForTimeout(85);
  }
  log("typeEnd", { label });
}
const mark = (label, extra = {}) => log("mark", { label, ...extra });

async function voiceQuestion(name, label) {
  const old = await page.evaluate(() => document.querySelector("#transcript-input")?.value ?? "");
  await page.evaluate((n) => { window.__clipName = n; }, name);
  await click(page.getByRole("button", { name: "開始錄音" }), "開始錄音");
  await page.waitForFunction(() => window.__clipStartedAt);
  const started = await page.evaluate(() => window.__clipStartedAt);
  const seconds = await page.evaluate(() => window.__clipSeconds);
  log("userVoice", { clip: name, start: Number(((started - t0) / 1000).toFixed(3)), dur: seconds, label });
  const stop = page.getByRole("button", { name: "停止錄音" });
  const { x, y } = await center(stop);
  await moveTo(x, y, 500);
  const wait = started + seconds * 1000 + 450 - Date.now();
  if (wait > 0) await page.waitForTimeout(wait);
  log("click", { x, y, label: "停止錄音" });
  await page.mouse.down(); await page.waitForTimeout(70); await page.mouse.up();
  await page.evaluate(() => { window.__clipStartedAt = undefined; });
  await click(page.getByLabel(/確認將這段錄音送出轉成文字/), "確認送出錄音");
  await click(page.getByRole("button", { name: "確認並轉成文字" }), "確認並轉成文字");
  const transcript = page.getByLabel("可編輯逐字稿");
  await transcript.waitFor({ timeout: 60_000 });
  await page.waitForFunction((prev) => { const el = document.querySelector("#transcript-input"); return el && el.value && el.value !== prev; }, old, { timeout: 60_000 });
  mark("transcript", { text: await transcript.inputValue() });
  await page.waitForTimeout(900);
  await click(page.getByRole("button", { name: /帶入問題欄/ }), "帶入問題欄");
  await page.waitForTimeout(400);
}
async function send(label) {
  const before = await page.locator(".answer-card").count();
  await click(page.getByRole("button", { name: /送出問題/ }), "送出問題");
  await page.locator(".answer-card").nth(before).waitFor({ timeout: 30_000 });
  const card = page.locator(".answer-card").nth(before);
  mark("answer", { label, text: await card.locator("h4").first().innerText() });
  return card;
}
async function readAloud(card, clip) {
  await card.scrollIntoViewIfNeeded();
  const button = card.getByRole("button", { name: "朗讀答案" });
  await click(button, "朗讀答案");
  log("systemVoice", { clip, start: now() + 0.35 });
}

// ---- 操作腳本 ----
try {
mark("start");
await page.waitForTimeout(900);
await scrollTo(page.locator(".intake-card"), 140, "workbench");
await page.waitForTimeout(400);
await click(page.getByRole("button", { name: /相交的兩條直線/ }), "相交的兩條直線", 800);
await page.getByText(/品質檢查通過/).first().waitFor({ timeout: 30_000 });
mark("sceneReady");
await scrollTo(page.locator(".scene-card"), 24, "scene");
await page.waitForTimeout(2200);

// 1. 語音問交點
await scrollTo(page.locator(".audio-tools"), 260, "voice");
await page.waitForTimeout(300);
await voiceQuestion("intersection", "兩條線在哪裡相交");
let card = await send("交點");
await card.scrollIntoViewIfNeeded();
await page.waitForTimeout(600);
await readAloud(card, "01-系統回答-intersection.wav");
await page.waitForTimeout(5600);

// 2. 打字問負小數
await scrollTo(page.locator("#question-input"), 200, "type");
await click(page.locator("#question-input"), "問題欄");
await typeText("線 A 在 x 等於負二點五時，y 是多少？", "負小數");
await page.waitForTimeout(300);
card = await send("負小數");
await card.scrollIntoViewIfNeeded();
await page.waitForTimeout(2200);

// 3. 語音追問另一條
await scrollTo(page.locator(".audio-tools"), 260, "voice2");
await voiceQuestion("another", "另一條呢");
card = await send("另一條");
await card.scrollIntoViewIfNeeded();
await page.waitForTimeout(500);
await readAloud(card, "03-系統回答-read_y.wav");
await page.waitForTimeout(5400);

// 4. 鍵盤沿 x 軸探索
await scrollTo(page.locator(".exploration-panel"), 160, "explore");
const slider = page.getByLabel("沿 x 軸探索位置");
await click(slider, "探索滑桿");
for (let i = 0; i < 5; i++) {
  await page.keyboard.press("ArrowRight");
  log("arrow", {});
  await page.waitForTimeout(750);
}
await page.waitForTimeout(800);

// 5. 刻度不足 → 拒答 → 教師核對
await page.evaluate(() => window.scrollTo({ top: 0, behavior: "smooth" }));
await page.waitForTimeout(800);
await click(page.getByRole("button", { name: /清除圖表/ }), "清除圖表");
await page.waitForTimeout(500);
await click(page.getByRole("dialog").getByRole("button", { name: "清除所有資料" }), "清除所有資料");
await page.getByRole("heading", { name: "選擇一張座標圖" }).waitFor();
await scrollTo(page.locator(".intake-card"), 140, "intake2");
await click(page.getByRole("button", { name: /刻度不足的座標圖/ }), "刻度不足的座標圖");
await page.getByText(/需要教師核對/).first().waitFor({ timeout: 30_000 });
mark("refusal");
await scrollTo(page.locator(".scene-card"), 24, "refusal");
await page.waitForTimeout(2600);
await click(page.getByRole("button", { name: /開啟教師核對模式/ }), "開啟教師核對模式");
await page.getByRole("heading", { name: "核對圖框、刻度與線段" }).waitFor();
await scrollTo(page.locator(".teacher-panel"), 40, "teacher");
await page.waitForTimeout(2600);
mark("end");
} catch (error) {
  writeFileSync(join(OUT, "events-failed.json"), JSON.stringify(events, null, 1));
  await page.screenshot({ path: join(OUT, "failed.png") });
  throw error;
}

await cdp.send("Page.stopScreencast");
await page.waitForTimeout(300);
writeFileSync(join(here, "events.json"), JSON.stringify({ viewport: { width: W, height: H }, scale: 1, cssZoom: 2, t0, events }, null, 1));
  writeFileSync(join(OUT, "events.json"), JSON.stringify({ viewport: { width: W, height: H }, scale: 1, cssZoom: 2, t0, frames: frames.map((f) => ({ file: f.file, t: Number((f.ts - t0 / 1000).toFixed(4)) })), events }, null, 1));
console.log(`frames ${frames.length}, duration ${now().toFixed(1)}s, events ${events.length}`);
await browser.close();
