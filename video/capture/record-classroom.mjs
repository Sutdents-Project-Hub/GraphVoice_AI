// 現行版課堂示範：真實本機工作台與 Whisper，合成語音代替麥克風。
// GRAPHVOICE_DEMO_REPO 指向已安裝依賴的主工作區；輸出均留在本 worktree。
// 無音軌；底部字幕與 SRT 使用同一組實際時間。只操作內建範例。
import { createRequire } from "node:module";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../..");
const require = createRequire(join(process.env.GRAPHVOICE_DEMO_REPO || repo, "web/package.json"));
const { chromium } = require("@playwright/test");

const OUT = join(here, "out-classroom");
const FRAMES = join(OUT, "frames");
rmSync(OUT, { recursive: true, force: true });
mkdirSync(FRAMES, { recursive: true });

const AUDIO = join(repo, "docs/delivery/video-kit/audio");
const clips = {
  intersection: readFileSync(join(AUDIO, "01-使用者-intersection.wav")).toString("base64"),
  another: readFileSync(join(AUDIO, "03-使用者-read_y.wav")).toString("base64"),
};

// 1600×900，原尺寸錄製。
const W = 1600;
const H = 900;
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
  document.addEventListener("DOMContentLoaded", () => { document.documentElement.style.zoom = "1"; install(); });
}, { clips });

const page = await context.newPage();
await page.goto("http://127.0.0.1:3216/");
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
// 字幕是錄製層，不變更應用程式或答案；底部保留 116px。
const cues = [];
async function subtitle(text) {
  const t = now();
  if (cues.length) cues[cues.length-1].end = t;
  cues.push({start:t,text});
  await page.evaluate(text => {
    let el = document.getElementById('__sub');
    if (!el) {
      el = document.createElement('div'); el.id='__sub';
      el.style.cssText='position:fixed;bottom:0;left:0;width:100%;height:110px;box-sizing:border-box;background:#111827;color:white;z-index:2147483640;display:flex;align-items:center;justify-content:center;text-align:center;white-space:pre-line;font:28px "PingFang TC",sans-serif;line-height:1.5;padding:12px 45px';
      document.body.append(el);
      const st=document.createElement('style');st.textContent='html{scroll-padding-bottom:130px}body{padding-bottom:140px!important}';document.head.append(st);
    }
    el.textContent=text;
  },text);
}
async function hold(ms=8000){await page.waitForTimeout(ms);}
async function show(locator){await locator.evaluate(el=>el.scrollIntoView({block:'start'}));await page.evaluate(()=>window.scrollBy(0,-35));await hold(600);}
async function title(text) {
 await page.evaluate(text=>{const e=document.createElement('div');e.id='__title';e.style.cssText='position:fixed;inset:0;background:#102337;color:white;z-index:2147483645;display:grid;place-items:center;text-align:center;white-space:pre-line;font:48px "PingFang TC"';e.textContent=text;document.body.append(e)},text);
 await hold(3000);await page.locator('#__title').evaluate(el=>el.remove());
}
try {
await subtitle('GraphVoice_AI 課堂示範｜聽見走勢，問出交點');
await title('GraphVoice_AI 課堂示範\n聽見走勢，問出交點');
await subtitle('按 Tab 找到「相交的兩條直線」，按 Enter 載入。\n等待刻度與線條通過檢查。');
const example=page.getByRole('button',{name:/相交的兩條直線/});
for(let i=0;i<45;i++){await page.keyboard.press('Tab');if(await example.evaluate(el=>el===document.activeElement))break;}
if(!await example.evaluate(el=>el===document.activeElement))throw Error('Tab 未抵達範例');
await hold(1500);await page.keyboard.press('Enter');
await page.getByText(/品質檢查通過/).first().waitFor({timeout:30000});
await show(page.locator('.scene-card'));await hold();
await click(page.getByRole('link',{name:'直接提問'}),'直接提問');
await subtitle('語音提問使用預錄的合成語音，代替真人麥克風。\n實際錄音送到本機 Whisper，轉寫後先核對文字。');
await show(page.locator('.audio-tools'));
await voiceQuestion('intersection','兩條線在哪裡相交');
await hold(5000);
await subtitle('確認逐字稿，再帶入問題欄並送出。\n答案由通過校驗的圖表資料計算。');
let card=await send('交點');await show(card);await hold(8000);
await subtitle(await card.locator('h4').innerText());await hold(7000);
await click(card.getByText('這個答案怎麼算？',{exact:true}),'展開計算方法');
await show(card.locator('.answer-evidence-details').first());
await subtitle('展開「這個答案怎麼算？」：看交點算法與擾動檢查。\n數值是讀圖估計，請一起看敏感度範圍。');await hold(10000);
await subtitle('打字問：線 A 在 x 等於負二點五時，y 是多少？');
await show(page.locator('#question-input'));await click(page.locator('#question-input'),'問題欄');
await typeText('線 A 在 x 等於負二點五時，y 是多少？','負小數');
card=await send('負小數');await show(card);await subtitle(await card.locator('h4').innerText());await hold(11000);
await subtitle('接著問「另一條呢？」：沿用上一題的 x，改查線 B。');
await show(page.locator('#question-input'));await click(page.locator('#question-input'),'問題欄');await typeText('另一條呢？','追問');
card=await send('另一條');await show(card);await subtitle(await card.locator('h4').innerText());await hold(11000);
await subtitle('前往聽圖，按「聽兩線走勢」，再用方向鍵沿 x 軸移動。\n這段實際會聽到兩個音，影片只錄到畫面。');
await click(page.getByRole('link',{name:'前往聽圖'}),'前往聽圖');await show(page.locator('.exploration-panel'));
await click(page.getByRole('button',{name:'聽兩線走勢'}),'聽兩線走勢');await hold(5000);
const stop=page.getByRole('button',{name:'停止播放走勢'});if(await stop.count())await stop.click();
const slider=page.getByLabel('沿 x 軸探索位置');await slider.focus();
for(let i=0;i<5;i++){await page.keyboard.press('ArrowRight');await hold(1200);}await hold(3000);
await subtitle('清除本次圖表與資料，再選「刻度不足的座標圖」。\n證據不足時，先看拒答原因。');
await click(page.getByRole('button',{name:/清除圖表與/}),'清除圖表');await hold(2000);
await click(page.getByRole('dialog').getByRole('button',{name:'清除所有資料'}),'清除所有資料');
await page.getByRole('heading',{name:'選擇一張座標圖'}).waitFor();
await click(page.getByRole('button',{name:/刻度不足的座標圖/}),'刻度不足');
await page.getByText(/需要教師核對/).first().waitFor({timeout:30000});
await show(page.locator('.scene-card'));mark('refusal',{text:await page.locator('.scene-card').innerText()});await hold(12000);
await subtitle('打開教師核對區：由教師依原圖核對，不能把猜測當答案。\n這裡只展示入口，尚未送出教師核對資料。');
await click(page.getByRole('button',{name:/開啟教師核對模式/}),'教師核對');
await show(page.getByRole('heading',{name:'核對圖框、刻度與線段'}));await hold(10000);
await subtitle('換你試試：講義第 2 頁');await title('換你試試：講義第 2 頁');mark('end');
} catch(error){
 writeFileSync(join(OUT,'events-failed.json'),JSON.stringify(events,null,2));
 await page.screenshot({path:join(OUT,'failed.png')});
 console.error(await page.locator('body').innerText());await browser.close();throw error;
}
cues[cues.length-1].end=now();
const stamp=t=>{const n=Math.round(t*1000);return `${String(Math.floor(n/3600000)).padStart(2,'0')}:${String(Math.floor(n/60000)%60).padStart(2,'0')}:${String(Math.floor(n/1000)%60).padStart(2,'0')},${String(n%1000).padStart(3,'0')}`};
writeFileSync(join(repo,'docs/delivery/GraphVoice_AI-課堂示範.srt'),cues.map((c,i)=>`${i+1}\n${stamp(c.start)} --> ${stamp(c.end)}\n${c.text}\n`).join('\n'));
await cdp.send("Page.stopScreencast");
await page.waitForTimeout(300);
writeFileSync(join(OUT, "timeline.json"), JSON.stringify({ viewport: { width: W, height: H }, scale: 1, cssZoom: 2, t0, events }, null, 1));
  writeFileSync(join(OUT, "events.json"), JSON.stringify({ viewport: { width: W, height: H }, scale: 1, cssZoom: 2, t0, frames: frames.map((f) => ({ file: f.file, t: Number((f.ts - t0 / 1000).toFixed(4)) })), events }, null, 1));
console.log(`frames ${frames.length}, duration ${now().toFixed(1)}s, events ${events.length}`);
await browser.close();
