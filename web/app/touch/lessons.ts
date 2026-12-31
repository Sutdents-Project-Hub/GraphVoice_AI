import type { AxisRange, Lesson, LessonLine } from "@/lib/lesson";

type Slope = { m: number; b: number };

function visible({ m, b }: Slope, x: AxisRange, y: AxisRange): [number, number] {
  if (m === 0) return [x.min, x.max];
  const ends = [(y.min - b) / m, (y.max - b) / m].sort((p, q) => p - q);
  return [Math.max(x.min, ends[0]), Math.min(x.max, ends[1])];
}

export function makeLesson(id: string, title: string, a: Slope, b: Slope, x: AxisRange, y: AxisRange): Lesson {
  const line = (key: "a" | "b", name: string, slope: Slope): LessonLine => {
    const [from, to] = visible(slope, x, y);
    return { id: key, name, ...slope, from, to };
  };
  const at = (b.b - a.b) / (a.m - b.m);
  return {
    id, title, x, y,
    lines: [line("a", "線 A", a), line("b", "線 B", b)],
    goal: { kind: "intersection", x: at, y: a.m * at + a.b },
  };
}

const range = (min: number, max: number): AxisRange => ({ min, max, tick: 1 });

export const LESSONS: Lesson[] = [
  makeLesson("cross", "一條往上，一條往下", { m: 0.5, b: 0.5 }, { m: -0.5, b: 3.5 }, range(0, 6), range(0, 4)),
  makeLesson("both-up", "兩條都往上", { m: 0.25, b: 1.5 }, { m: 1, b: -1.5 }, range(0, 6), range(0, 4)),
  makeLesson("negative", "座標有負數", { m: -0.5, b: 0 }, { m: 1, b: 1.5 }, range(-3, 3), range(-2, 2)),
];
