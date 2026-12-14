import { describe, expect, it } from "vitest";
import { commonVisibleXDomain, formatQuestionNumber, pickImagePoint, projectValueToPixel, stepValue, suggestedX, visibleRangesLabel } from "../lib/workbench";

describe("工作台圖面座標工具", () => {
  it("依圖內區間取適合練習的 x，不固定拿圖外的 2 或被遮住的點", () => {
    expect(suggestedX([4, 16])).toBe("10");
    expect(suggestedX([-6, 6])).toBe("2");
    expect(suggestedX([-0.035, -0.025])).toBe("-0.03");
    expect(suggestedX([1e-10, 2e-10])).toBeUndefined();
  });

  it("將縮放後圖片內點擊位置換算成原圖像素", () => {
    expect(pickImagePoint(150, 125, { left: 50, top: 25, width: 200, height: 200 }, 800, 600)).toEqual({ x: 400, y: 300 });
    expect(pickImagePoint(49, 125, { left: 50, top: 25, width: 200, height: 200 }, 800, 600)).toBeUndefined();
  });

  it("以已驗證的軸映射把數值位置投影回原圖像素", () => {
    expect(projectValueToPixel(5, { a: -0.025, b: 11 })).toBe(240);
    expect(projectValueToPixel(5, { a: 0, b: 11 })).toBeUndefined();
  });

  it("依兩條線的共同可見區間提供有限步進位置", () => {
    const domain = commonVisibleXDomain([
      { visible_x_intervals: [[-4, 5], [8, 12]] },
      { visible_x_intervals: [[-2, 3], [10, 13]] },
    ]);
    expect(domain).toEqual([-2, 3]);
    expect(stepValue(domain!, 5, 10)).toBe(0.5);
    expect(commonVisibleXDomain([{ visible_x_intervals: [[0, 1]] }])).toBeUndefined();
    expect(commonVisibleXDomain([{ visible_x_intervals: [[0, 1]] }, { visible_x_intervals: [[2, 3]] }])).toBeUndefined();
  });

  it("將步進數字格式化為不含千分位的 API 問句數字", () => {
    expect(formatQuestionNumber(1000)).toBe("1000");
    expect(formatQuestionNumber(-1.5)).toBe("-1.5");
    expect(formatQuestionNumber(1 / 3)).toBe("0.33333333");
  });

  it("圖例遮住線段時朗讀全部可見範圍並說明中間不可查", () => {
    expect(visibleRangesLabel([[-4, 5]])).toBe("-4 至 5");
    expect(visibleRangesLabel([[-4, 1.25], [3.5, 8]])).toBe("-4 至 1.25、3.5 至 8（共 2 段，中間被遮住的部分不可查）");
    expect(visibleRangesLabel([])).toBe("尚未確認");
    expect(visibleRangesLabel([["a", 1]])).toBe("尚未確認");
  });
});
