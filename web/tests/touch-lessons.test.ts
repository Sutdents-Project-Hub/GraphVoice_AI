import { describe, expect, it } from "vitest";
import { LESSONS } from "../app/touch/lessons";
import { SHEET, toSheet } from "../lib/lesson";

describe("摸圖練習題", () => {
  it.each(LESSONS)("$title：交點同時在兩條線上，也在圖板裡", lesson => {
    for (const line of lesson.lines) {
      expect(line.m * lesson.goal.x + line.b).toBeCloseTo(lesson.goal.y);
      for (const x of [line.from, line.to]) {
        const y = line.m * x + line.b;
        expect(x).toBeGreaterThanOrEqual(lesson.x.min);
        expect(x).toBeLessThanOrEqual(lesson.x.max);
        expect(y).toBeGreaterThanOrEqual(lesson.y.min - 1e-9);
        expect(y).toBeLessThanOrEqual(lesson.y.max + 1e-9);
      }
    }
    const goal = toSheet(lesson, lesson.goal.x, lesson.goal.y);
    // Far enough from the border that a fingertip fits, and that the end points give nothing away.
    expect(goal.x).toBeGreaterThan(SHEET.plot.left + 25);
    expect(goal.x).toBeLessThan(SHEET.plot.left + SHEET.plot.width - 25);
  });
});
