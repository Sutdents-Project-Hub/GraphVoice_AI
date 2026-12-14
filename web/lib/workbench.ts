export type PixelPoint = { x: number; y: number };
export type ImageRect = { left: number; top: number; width: number; height: number };
export type AffineMapping = { a: number; b: number };
export type NumericInterval = [number, number];

export function pickImagePoint(
  clientX: number,
  clientY: number,
  rect: ImageRect,
  naturalWidth: number,
  naturalHeight: number,
): PixelPoint | undefined {
  if (rect.width <= 0 || rect.height <= 0 || naturalWidth <= 0 || naturalHeight <= 0) return undefined;
  const offsetX = clientX - rect.left;
  const offsetY = clientY - rect.top;
  if (offsetX < 0 || offsetY < 0 || offsetX > rect.width || offsetY > rect.height) return undefined;
  return {
    x: Math.round((offsetX / rect.width) * naturalWidth * 100) / 100,
    y: Math.round((offsetY / rect.height) * naturalHeight * 100) / 100,
  };
}

export function projectValueToPixel(value: number, mapping: AffineMapping): number | undefined {
  if (!Number.isFinite(value) || !Number.isFinite(mapping.a) || !Number.isFinite(mapping.b) || mapping.a === 0) return undefined;
  const pixel = (value - mapping.b) / mapping.a;
  return Number.isFinite(pixel) ? pixel : undefined;
}

export function formatQuestionNumber(value: number): string {
  return new Intl.NumberFormat("en-US", { useGrouping: false, maximumFractionDigits: 8 }).format(value);
}

// Prefer a short, editable x safely inside the longest jointly visible segment.
export function suggestedX(domain: NumericInterval): string | undefined {
  const [low, high] = domain;
  const margin = (high - low) / 8;
  const inside = (value: number) => low + margin < value && value < high - margin;
  if (inside(2)) return "2";
  const middle = (low + high) / 2;
  for (let decimals = 0; decimals <= 8; decimals++) {
    const x = Number(middle.toFixed(decimals));
    if (inside(x)) return formatQuestionNumber(x);
  }
}

export function commonVisibleXDomain(series: unknown[]): NumericInterval | undefined {
  if (series.length !== 2) return undefined;
  const intervals = series.map((item) => {
    if (item === null || typeof item !== "object") return [];
    const visible = (item as { visible_x_intervals?: unknown }).visible_x_intervals;
    if (!Array.isArray(visible)) return [];
    return visible.flatMap((interval): NumericInterval[] => {
      if (!Array.isArray(interval) || interval.length !== 2) return [];
      const [min, max] = interval;
      return typeof min === "number" && typeof max === "number" && Number.isFinite(min) && Number.isFinite(max) && min < max
        ? [[min, max]]
        : [];
    });
  });
  const common = intervals[0].flatMap(([left, right]) => intervals[1].flatMap((interval) => {
    const min = Math.max(left, interval[0]);
    const max = Math.min(right, interval[1]);
    return min < max ? [[min, max] as NumericInterval] : [];
  }));
  if (!common.length) return undefined;
  return common.reduce((best, interval) => (interval[1] - interval[0] > best[1] - best[0] ? interval : best));
}

export function stepValue(domain: NumericInterval, step: number, totalSteps: number): number | undefined {
  if (!Number.isFinite(domain[0]) || !Number.isFinite(domain[1]) || domain[0] >= domain[1]) return undefined;
  if (!Number.isInteger(step) || !Number.isInteger(totalSteps) || totalSteps < 1 || step < 0 || step > totalSteps) return undefined;
  return domain[0] + ((domain[1] - domain[0]) * step) / totalSteps;
}

export function visibleRangesLabel(value: unknown): string {
  const formatter = new Intl.NumberFormat("zh-Hant-TW", { maximumFractionDigits: 2, signDisplay: "negative" });
  const ranges = (Array.isArray(value) ? value : []).flatMap((interval): string[] => {
    if (!Array.isArray(interval) || interval.length !== 2) return [];
    const [min, max] = interval;
    return typeof min === "number" && typeof max === "number" && Number.isFinite(min) && Number.isFinite(max)
      ? [`${formatter.format(min)} 至 ${formatter.format(max)}`]
      : [];
  });
  if (!ranges.length) return "尚未確認";
  if (ranges.length === 1) return ranges[0];
  return `${ranges.join("、")}（共 ${ranges.length} 段，中間被遮住的部分不可查）`;
}
