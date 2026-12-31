import { readdirSync } from "node:fs";
import { basename, resolve } from "node:path";
import { expect, test } from "@playwright/test";

// The whole teacher path against the real backend. No outside model is called: the page never asks for one.
const api = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100";
// Extra pictures stay out of the repository; point this at a folder to try them.
const folder = process.env.GRAPHVOICE_CHARTS;

test.beforeEach(async ({ request, page }) => {
  const service = await request.get(`${api}/healthz`).catch(() => undefined);
  test.skip(!service?.ok(), "本機 FastAPI 尚未啟動。");
  await page.addInitScript(() => { SpeechSynthesis.prototype.speak = () => {}; });
  await page.goto("/touch");
});

test("上傳內建範例圖，走到開始練習", async ({ request, page }) => {
  const [example] = await (await request.get(`${api}/v1/examples`)).json() as { id: string }[];
  const image = await (await request.get(`${api}/v1/examples/${example.id}`)).body();
  const sent = page.waitForRequest(/\/v1\/touch\/read$/);
  await page.getByLabel("上傳函數圖").setInputFiles({ name: "chart.png", mimeType: "image/png", buffer: image });
  expect((await sent).headers()["x-graphvoice-use-provider"]).toBeUndefined();
  await expect(page.getByText("圖已核對，可以開始練習。")).toBeVisible({ timeout: 30_000 });
  await expect(page.getByRole("link", { name: "列印凸線圖" })).toHaveAttribute("href", /^blob:/);
  await page.getByRole("button", { name: "沒有鏡頭，用觸控練習" }).click();
  await expect(page.getByRole("application")).toHaveAttribute("data-active", "true");
});

for (const file of folder ? readdirSync(folder).filter(name => /\.(png|jpe?g)$/i.test(name)).sort() : []) {
  test(`${file}：能出題就能練習，不能出題就說明原因`, async ({ page }) => {
    await page.getByLabel("上傳函數圖").setInputFiles(resolve(folder!, file));
    const ready = page.getByText("圖已核對，可以開始練習。");
    const doubt = page.getByRole("heading", { name: "這張圖還不能出題" });
    await expect(ready.or(doubt)).toBeVisible({ timeout: 30_000 });
    if (await ready.isVisible()) {
      await page.getByRole("button", { name: "沒有鏡頭，用觸控練習" }).click();
      await expect(page.getByRole("application")).toHaveAttribute("data-active", "true");
    } else await expect(page.getByRole("listitem").first()).not.toBeEmpty();
    await page.screenshot({ path: test.info().outputPath(`${basename(file)}.png`) });
  });
}
