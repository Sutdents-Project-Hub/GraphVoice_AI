// Optional, local checks. Keep teacher input and the exercise key outside the app.
import { chromium, expect } from "@playwright/test";
import { createHash, randomUUID } from "node:crypto";
import { readFile } from "node:fs/promises";
import { resolve } from "node:path";

const scenes = "http://127.0.0.1:8100/v1/scenes";
const headers = { "X-GraphVoice-Session": randomUUID() };
const json = async path => JSON.parse(await readFile(new URL(path, import.meta.url), "utf8"));

async function exercises(page) {
  await page.goto(new URL("../../docs/delivery/graph-lab.html", import.meta.url).href);
  let correct = 0, blocked = 0;
  for (let a = -2; a <= 2; a++) {
    for (let b = -2; b <= 2; b++) {
      await page.selectOption("#a", { index: a + 2 });
      await page.selectOption("#b", { index: b + 2 });
      for (const mode of ["normal", "fault"]) {
        const download = page.waitForEvent("download");
        await page.locator("#" + mode).click();
        const buffer = await readFile(await (await download).path());
        const response = await page.request.post(scenes, {
          headers, multipart: { image: { name: "graph.png", mimeType: "image/png", buffer } },
        });
        expect(response.ok()).toBeTruthy();
        const { scene } = await response.json();
        const url = scenes + "/" + scene.scene_id;
        try {
          if (mode === "fault") {
            expect(scene.quality.status).not.toBe("ready");
            expect(scene.quality.reason_codes).toContain("X_TICK_RESIDUAL");
            blocked++;
            continue;
          }
          expect(scene.quality.status).toBe("ready");
          for (const [text, x, y] of [
            ["兩條線在哪裡相交？", b - a, (a + b) / 2],
            ["線 A 在 x=0 時，y 是多少？", 0, a],
            ["線 B 在 x=0 時，y 是多少？", 0, b],
          ]) {
            const result = await (await page.request.post(url + "/questions", { headers, data: { text } })).json();
            expect(result.status).toBe("answered");
            expect(Math.abs(result.values.x - x)).toBeLessThan(0.1);
            expect(Math.abs(result.values.y - y)).toBeLessThan(0.1);
            correct++;
          }
        } finally {
          await page.request.delete(url, { headers });
        }
      }
    }
  }
  console.log({ practiceCorrect: correct, tickErrorsBlocked: blocked });
}

async function teacherReplay(page, folder) {
  const research = "../../backend/research/";
  const spec = await json(research + "open-materials/spec.json");
  for (const n of [1, 2]) {
    const record = await json(research + `evidence/open-materials-20261213/teacher-simulation-${n}.json`);
    const buffer = await readFile(resolve(folder, record.source + ".png"));
    expect(createHash("sha256").update(buffer).digest("hex")).toBe(record.input_sha256);
    await page.goto("http://127.0.0.1:3215");
    await page.getByRole("button", { name: /相交的兩條直線/ }).waitFor();
    await page.locator('input[type="file"]').setInputFiles({ name: "book.png", mimeType: "image/png", buffer });
    await expect(page.locator(".mode-tag")).toHaveText("自動解析模式", { timeout: 30000 });
    const item = spec.items[n - 1];
    async function verifyAnswers(mode) {
      for (const q of item.questions) {
        const result = page.waitForResponse(r => r.url().endsWith("/questions") && r.request().method() === "POST");
        await page.locator("#question-input").fill(q.text);
        await page.locator("#question-input").press("Enter");
        const row = await (await result).json();
        expect(row.source_mode).toBe(mode);
        if (q.kind === "intersection" && item.expected.intersection === "no_visible_intersection") {
          expect(row.status).toBe("no_visible_intersection");
          expect(row.values.x).toBeNull();
          expect(row.values.y).toBeNull();
        } else {
          expect(row.status).toBe("answered");
          const line = item.lines[q.id === "read_y_a" ? "red" : "blue"];
          const [x, y] = q.kind === "intersection" ? item.expected.intersection : [q.x, line.m * q.x + line.b];
          expect(Math.abs(row.values.x - x)).toBeLessThanOrEqual(spec.tolerance);
          expect(Math.abs(row.values.y - y)).toBeLessThanOrEqual(spec.tolerance);
        }
        await expect(page.locator(".answer-card").last()).toContainText(mode === "image_only" ? "自動解析資料" : "教師核對資料");
        console.log(record.source, mode, row.display_text);
      }
    }
    await verifyAnswers("image_only");
    await page.getByRole("button", { name: /開啟教師核對模式/ }).click();
    await expect(page.locator("#teacher-panel")).toBeVisible();
    const input = record.manual_input;
    for (const [edge, px] of Object.entries(input.plot_box_px)) {
      await page.locator("#teacher-box-" + edge).fill(String(px));
    }
    for (const axis of ["x", "y"]) {
      // Automatic OCR may prefill more ticks than the recorded teacher input.
      for (const field of ["pixel", "value"]) {
        for (const box of await page.locator(`input[id^="${axis}-${field}-"]`).all()) await box.clear();
      }
      for (const [index, tick] of input[axis + "_ticks"].entries()) {
        for (const field of ["pixel", "value"]) {
          await page.locator(`#${axis}-${field}-${index}`).fill(String(tick[field]));
        }
      }
    }
    for (const [i, line] of input.series.entries()) {
      const editor = page.locator(".line-editor").nth(i);
      await editor.getByLabel("顯示名稱").fill(line.display_name);
      await editor.locator('input[type="color"]').fill(line.color_hex);
      const coords = line.points.flatMap(p => [p.x, p.y]);
      for (const [j, val] of coords.entries()) {
        await editor.getByRole("spinbutton").nth(j).fill(String(val));
      }
    }
    await page.getByLabel("核對原因").fill(input.reason);
    await page.getByLabel(/確認送出教師校正/).check();
    await page.getByRole("button", { name: "送出並重新驗證" }).click();
    await expect(page.locator(".mode-tag")).toHaveText("教師核對模式");
    await verifyAnswers("teacher_prepared");
    await page.getByRole("button", { name: "清除圖表與相關資料" }).click();
    const deleted = page.waitForResponse(r => r.request().method() === "DELETE");
    await page.getByRole("button", { name: "清除所有資料" }).click();
    expect((await deleted).status()).toBe(204);
  }
}

const browser = await chromium.launch({ channel: "chrome" });
try {
  const page = await browser.newPage();
  if (process.argv[2]) await teacherReplay(page, process.argv[2]);
  else await exercises(page);
} finally {
  await browser.close();
}
