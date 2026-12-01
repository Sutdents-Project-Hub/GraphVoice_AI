// 片中用到的靜態素材：W3C WCAG 2.2「非文字內容」說明頁截圖，以及錄影中載入範例後的圖表證據特寫。
import { createRequire } from "node:module";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
const here = dirname(fileURLToPath(import.meta.url));
const repo = resolve(here, "../..");
const require = createRequire(join(repo, "web/package.json"));
const { chromium } = require("@playwright/test");
const OUT = join(repo, "video/film/assets/img");
const browser = await chromium.launch({ channel: "chrome" });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 });
await page.goto("https://www.w3.org/WAI/WCAG22/Understanding/non-text-content", { waitUntil: "networkidle" });
await page.screenshot({ path: join(OUT, "wcag-non-text-content.png") });
const box = await page.evaluate(() => {
  const el = [...document.querySelectorAll("p, li, blockquote")].find((n) => /text alternative that serves the equivalent purpose/i.test(n.textContent));
  if (!el) return null;
  const r = el.getBoundingClientRect();
  return { x: r.x, y: r.y, width: r.width, height: r.height, text: el.textContent.trim().slice(0, 160) };
});
console.log(JSON.stringify(box));
await browser.close();
