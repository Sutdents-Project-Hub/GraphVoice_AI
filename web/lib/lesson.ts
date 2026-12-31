// Shared contract: tactile sheet (backend/app/tactile.py) -> finger tracker -> coach.
// Sheet coordinates are millimetres on A4 landscape, origin at the top-left corner.
export const SHEET = {
  width: 297,
  height: 210,
  plot: { left: 42, top: 28, width: 210, height: 140 },
  // ArUco DICT_4X4_50. `at` is the marker centre; id 0 is top-left, then clockwise.
  marker: {
    size: 16,
    at: [
      [14, 14], [148.5, 14], [283, 14], [283, 105],
      [283, 196], [148.5, 196], [14, 196], [14, 105],
    ],
  },
} as const;

export type AxisRange = { min: number; max: number; tick: number };
export type LessonLine = {
  id: "a" | "b";
  name: string;
  m: number;
  b: number;
  // Visible x range of this line, in data units.
  from: number;
  to: number;
};
export type Lesson = {
  id: string;
  title: string;
  x: AxisRange;
  y: AxisRange;
  lines: [LessonLine, LessonLine];
  goal: { kind: "intersection"; x: number; y: number };
};

export type SheetPoint = { x: number; y: number };
// One tracker reading. `at` is null when the finger cannot be located; never guess.
// `held` marks a brief repeat of the last position, which must not count as a new measurement.
export type FingerReading = { t: number; at: SheetPoint | null; held?: boolean };

export function toSheet(lesson: Lesson, x: number, y: number): SheetPoint {
  const { left, top, width, height } = SHEET.plot;
  return {
    x: left + ((x - lesson.x.min) / (lesson.x.max - lesson.x.min)) * width,
    y: top + ((lesson.y.max - y) / (lesson.y.max - lesson.y.min)) * height,
  };
}

export function toData(lesson: Lesson, point: SheetPoint): { x: number; y: number } {
  const { left, top, width, height } = SHEET.plot;
  return {
    x: lesson.x.min + ((point.x - left) / width) * (lesson.x.max - lesson.x.min),
    y: lesson.y.max - ((point.y - top) / height) * (lesson.y.max - lesson.y.min),
  };
}

/** Which raised lines a fingertip at this spot would feel. */
export function feels(lesson: Lesson, point: SheetPoint): boolean[] {
  return lesson.lines.map(({ m, b, from, to }) => {
    const p = toSheet(lesson, from, m * from + b), q = toSheet(lesson, to, m * to + b);
    const dx = q.x - p.x, dy = q.y - p.y;
    const u = Math.max(0, Math.min(1, ((point.x - p.x) * dx + (point.y - p.y) * dy) / (dx * dx + dy * dy)));
    return Math.hypot(point.x - p.x - u * dx, point.y - p.y - u * dy) <= 5;
  });
}

export const SAMPLE_LESSON: Lesson = {
  id: "sample",
  title: "兩條相交的直線",
  x: { min: 0, max: 6, tick: 1 },
  y: { min: 0, max: 4, tick: 1 },
  lines: [
    { id: "a", name: "線 A", m: 0.5, b: 0.5, from: 0, to: 6 },
    { id: "b", name: "線 B", m: -0.5, b: 3.5, from: 0, to: 6 },
  ],
  goal: { kind: "intersection", x: 3, y: 2 },
};
