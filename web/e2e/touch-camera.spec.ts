import { writeFileSync } from "node:fs";
import { expect, test } from "@playwright/test";

// Chrome plays this clip as if it were the camera. Build it with
// backend/research/finger_video/make_video.py; it is a composite, not a real learner.
const clip = process.env.GRAPHVOICE_HAND_VIDEO;
test.skip(!clip, "未指定 GRAPHVOICE_HAND_VIDEO，略過鏡頭流程。");
test.use({
  permissions: ["camera"],
  launchOptions: { args: [
    "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", `--use-file-for-fake-video-capture=${clip}`,
  ] },
});

test("鏡頭看手指：對準圖、走偏提示、停在交點後答對", async ({ page }) => {
  test.setTimeout(100_000);
  await page.addInitScript(() => {
    const rows: [number, number, number][] = [], states: [number, string][] = [], spoken: string[] = [];
    Object.assign(window, { rows, states, spoken });
    SpeechSynthesis.prototype.speak = line => { spoken.push(line.text); };
    const look = () => {
      const finger = document.querySelector("svg[role=application] g[class*=finger]");
      const at = finger?.getAttribute("transform")?.match(/[\d.]+/g)?.map(Number);
      rows.push([performance.now(), ...(finger?.hasAttribute("data-on") && at ? at : [-1, -1]) as [number, number]]);
      const state = document.querySelector("[class*=camera] p")?.textContent ?? "";
      if (states.at(-1)?.[1] !== state) states.push([performance.now(), state]);
      requestAnimationFrame(look);
    };
    requestAnimationFrame(look);
  });
  await page.goto("/touch");
  await page.getByLabel("手指位置").selectOption("camera");
  await page.getByRole("button", { name: "開始練習" }).click();
  const teacher = page.getByRole("complementary", { name: "老師看的" });
  try {
    await expect(teacher.getByText("看得到手指。")).toBeVisible({ timeout: 45_000 });
    await expect(teacher.locator("[aria-current=step]")).toContainText("方向音", { timeout: 20_000 });
    await page.screenshot({ path: test.info().outputPath("camera.png") });
    // Freeze the page for longer than the smoothing window; the finger must resume where it was.
    await page.evaluate(() => { const until = performance.now() + 600; while (performance.now() < until); });
    await expect(teacher.getByText("看得到手指。")).toBeVisible({ timeout: 3000 });
    // The clip rests on the crossing for six seconds.
    await expect.poll(() => page.evaluate(() => {
      const rows = (window as unknown as { rows: [number, number, number][] }).rows.slice(-70);
      return Math.max(...rows.map(row => Math.hypot(row[1] - 147, row[2] - 98)));
    }), { timeout: 25_000, intervals: [200] }).toBeLessThan(8);
    await page.keyboard.press("Enter");
    await expect(page.getByText("答對了")).toBeVisible();
    await page.screenshot({ path: test.info().outputPath("camera-done.png") });
  } finally {
    const log = await page.evaluate(() => {
      const { rows, states, spoken } = window as unknown as Record<string, unknown[]>;
      return { rows, states, spoken };
    });
    if (process.env.GRAPHVOICE_HAND_LOG) writeFileSync(`${process.env.GRAPHVOICE_HAND_LOG}-${test.info().repeatEachIndex}.json`, JSON.stringify(log));
  }
});
