// Plays a clip from make_video.py as the camera and compares what the page reports with the truth.
//   node backend/research/finger_video/measure.mjs clip.mjpeg truth.json [page address]
import { readFileSync, writeFileSync } from "node:fs";
import { createRequire } from "node:module";
const { chromium } = createRequire(new URL("../../../web/package.json", import.meta.url))("@playwright/test");

const [clip, truthPath, address = "http://127.0.0.1:3215/touch"] = process.argv.slice(2);
const { fps, tip_mm: tips } = JSON.parse(readFileSync(truthPath, "utf8"));
const browser = await chromium.launch({ channel: "chrome", args: [
  "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-video-capture=${clip}`,
] });
const page = await (await browser.newContext({ permissions: ["camera"], viewport: { width: 1440, height: 900 } })).newPage();
await page.addInitScript(() => {
  const rows = [], states = [], spoken = [];
  Object.assign(window, { rows, states, spoken });
  SpeechSynthesis.prototype.speak = line => { spoken.push(line.text); };
  const look = () => {
    const finger = document.querySelector("svg[role=application] g[class*=finger]");
    const at = finger?.getAttribute("transform")?.match(/[\d.]+/g)?.map(Number);
    rows.push([performance.now(), ...(finger?.hasAttribute("data-on") && at ? at : [-1, -1])]);
    const state = document.querySelector("[class*=status]")?.textContent ?? "";
    if (states.at(-1)?.[1] !== state) states.push([Math.round(performance.now()), state]);
    requestAnimationFrame(look);
  };
  requestAnimationFrame(look);
});
await page.goto(address);
await page.getByRole("button", { name: "開始練習" }).click();
const goal = [147, 98];
const deadline = Date.now() + tips.length / fps * 1000 + 8000;
let solved = false;
while (Date.now() < deadline && !solved) {
  await page.waitForTimeout(250);
  // Confirm like a learner would: only after resting in one place for three seconds. Counting frames
  // instead would never confirm on a busy computer.
  const rest = await page.evaluate(() => window.rows.filter(row => row[0] > performance.now() - 3000));
  const middle = rest.at(-1);
  if (!middle || rest.some(row => row[1] < 0 || Math.hypot(row[1] - middle[1], row[2] - middle[2]) > 5)) continue;
  if (Math.hypot(middle[1] - goal[0], middle[2] - goal[1]) > 20) continue;
  await page.keyboard.press("Enter");
  solved = await page.getByText("答對了").isVisible({ timeout: 500 }).catch(() => false);
}
const shot = process.env.GRAPHVOICE_SHOT;
if (shot) await page.screenshot({ path: shot });
const log = await page.evaluate(() => ({ rows: window.rows, states: window.states, spoken: window.spoken }));
await browser.close();
if (process.env.GRAPHVOICE_HAND_LOG) writeFileSync(process.env.GRAPHVOICE_HAND_LOG, JSON.stringify(log));

// The clip starts some time after the page does, so find the shift that fits best.
const seen = log.rows.filter(row => row[1] >= 0);
if (!seen.length) {
  console.log(JSON.stringify({ clip: clip.split("/").at(-1), solved, states: log.states }, null, 1));
  process.exit(1);
}
const at = (t, shift) => tips[Math.round((t - shift) / 1000 * fps)];
const errors = shift => seen.flatMap(([t, x, y]) => { const p = at(t, shift); return p ? [Math.hypot(p[0] - x, p[1] - y)] : []; }).sort((a, b) => a - b);
let best = { shift: 0, score: Infinity };
for (let shift = 0; shift < 12000; shift += 20) {
  const list = errors(shift);
  if (list.length < seen.length * 0.5) continue;
  const score = list.reduce((sum, value) => sum + Math.min(value, 30), 0) / list.length;
  if (score < best.score) best = { shift, score };
}
const list = errors(best.shift), pick = q => Number(list[Math.min(list.length - 1, Math.floor(list.length * q))].toFixed(1));
const last = seen.at(-1)[0];
const present = log.rows.filter(([t]) => t <= last && at(t, best.shift));
console.log(JSON.stringify({
  clip: clip.split("/").at(-1), solved,
  error_mm: { median: pick(0.5), p95: pick(0.95), max: pick(1) },
  lost_while_present: Number((present.filter(row => row[1] < 0).length / present.length).toFixed(3)),
  // A reading within the 250 ms smoothing window after the hand leaves is expected.
  frames_reported_without_learner: seen.filter(([t]) => !at(t, best.shift) && !at(t - 350, best.shift)).length,
  states: log.states.map(([t, s]) => `${((t - best.shift) / 1000).toFixed(1)}s ${s}`),
}, null, 1));
