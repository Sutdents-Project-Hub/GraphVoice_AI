import { expect, it } from "vitest";
import { createCoach, leaksAnswer, type CoachEvent, type CoachMemory, type CoachOptions, type Strategy } from "../lib/coach";
import { SAMPLE_LESSON, SHEET, toSheet, type Lesson } from "../lib/lesson";

// SIMULATED learners. Every number below is an assumption fixed before the first run.
// This checks the coaching logic; it is not evidence that real students learn more.
const ERRORS = ["jump", "overshoot", "stuck", "offline", "wander"] as const;
type Kind = (typeof ERRORS)[number] | "normal";
const RESPONDERS: Record<string, Record<Strategy, number>> = {
  tone: { tone: 0.8, hint: 0.2, split: 0.3, restart: 0.2 },
  verbal: { tone: 0.2, hint: 0.8, split: 0.4, restart: 0.3 },
  steps: { tone: 0.2, hint: 0.2, split: 0.8, restart: 0.4 },
  restart: { tone: 0.2, hint: 0.2, split: 0.3, restart: 0.8 },
};
const HAZARD = 0.12; // chance per second that this learner's typical error starts
const RECOVER = 0.03; // chance per second of recovering without help
const NOTICE = { normal: 0.9, error: 0.35 }; // chance of noticing the crossing on one pass
const LEARN = 0.25; // noticing improves after each effective intervention
const SPEED = 40, TICK = 100, LIMIT = 180_000, JITTER = 1.5, STOP_SD = 3;

function mulberry(seed: number) {
  return () => {
    seed = (seed + 0x6d2b79f5) | 0;
    let v = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    v = (v + Math.imul(v ^ (v >>> 7), 61 | v)) ^ v;
    return ((v ^ (v >>> 14)) >>> 0) / 4294967296;
  };
}
const LESSONS: Lesson[] = [SAMPLE_LESSON, {
  ...SAMPLE_LESSON, id: "steep",
  lines: [{ ...SAMPLE_LESSON.lines[0], m: 0.25, b: 1.5 }, { ...SAMPLE_LESSON.lines[1], m: -0.5, b: 3.75 }],
  goal: { kind: "intersection", x: 3, y: 2.25 },
}, {
  ...SAMPLE_LESSON, id: "left",
  lines: [{ ...SAMPLE_LESSON.lines[0], m: 0.4, b: 1 }, { ...SAMPLE_LESSON.lines[1], m: -0.6, b: 3 }],
  goal: { kind: "intersection", x: 2, y: 1.8 },
}];
const { left, width }: { left: number; width: number } = SHEET.plot;

function simulate(kind: Kind, responds: Record<Strategy, number>, options: CoachOptions, seed: number) {
  const random = mulberry(seed);
  const normal = () => Math.sqrt(-2 * Math.log(random() + 1e-12)) * Math.cos(2 * Math.PI * random());
  const lesson = LESSONS[seed % LESSONS.length];
  const goal = toSheet(lesson, lesson.goal.x, lesson.goal.y);
  const heightAt = (index: number, x: number) => {
    const line = lesson.lines[index], value = lesson.x.min + (x - left) / width * (lesson.x.max - lesson.x.min);
    return toSheet(lesson, value, line.m * value + line.b).y;
  };
  const coach = createCoach(lesson, options);
  const heard: CoachEvent[] = [];
  let x = left, index = 0, dir = 1, trouble = false, notice = kind === "normal" ? NOTICE.normal : NOTICE.error;
  let offset = 0, stop = 0, target: number | null = null, helpAt = 0;
  let wx = 0, wy = 0;
  const use = (e: CoachEvent) => {
    const strategy: Strategy | null = e.kind === "tone" ? "tone" : e.kind === "ask" ? "split"
      : e.kind === "restart" ? "restart" : e.kind === "say" ? "hint" : null;
    if (!strategy) return;
    let effective = random() < responds[strategy];
    if (e.kind === "ask" && e.say!.includes("現在摸")) {
      // Told which line it is when wrong; that is a spoken hint.
      const truth = index ? "b" : "a";
      heard.push(...coach.answer(effective || !trouble ? truth : truth === "a" ? "b" : "a"));
      effective ||= random() < responds.hint;
    } else if (e.kind === "ask") {
      // Answers both parts when this approach suits the learner; otherwise gives up.
      let next: CoachEvent[] = [e];
      for (let i = 0; i < 4 && next[0]?.kind === "ask"; i++) {
        const end = next[0].say!.includes("左") ? left : left + width;
        const truth = heightAt(0, end) < heightAt(1, end) ? "a" : "b";
        next = coach.answer(effective ? truth : truth === "a" ? "b" : "a");
        heard.push(...next);
      }
    }
    if (kind === "normal") effective = false;
    if (effective) { helpAt = clock + 1000; }
    if (e.kind === "restart" && effective) { x = left; index = 0; dir = 1; }
  };
  let clock = 0;
  for (; clock < LIMIT; clock += TICK) {
    const dt = TICK / 1000;
    if (helpAt && clock >= helpAt) { helpAt = 0; trouble = false; notice = Math.min(0.95, notice + LEARN); offset = 0; }
    if (trouble && random() < RECOVER * dt) { trouble = false; offset = 0; }
    let p;
    if (target !== null) {
      x += Math.sign(target - x) * Math.min(SPEED * dt, Math.abs(target - x));
      p = { x: x + normal() * 0.4, y: heightAt(index, x) + normal() * 0.4 };
      if (Math.abs(target - x) < 0.01 && (stop += TICK) >= 1500) {
        const result = coach.confirm();
        heard.push(...result);
        if (result[0].kind === "correct") return { ok: true, time: clock, heard, lesson, report: coach.report(), memory: coach.memory() };
        target = null; stop = 0; result.slice(1).forEach(use);
      }
    } else {
      if (!trouble && kind !== "normal" && random() < HAZARD * dt) {
        trouble = true;
        if (kind === "offline") offset = (random() < 0.5 ? -1 : 1) * (18 + random() * 14);
        if (kind === "wander") { wx = x; wy = heightAt(index, x); }
        if (kind === "jump") index = 1 - index;
      }
      const before = Math.sign(x - goal.x);
      if (trouble && kind === "stuck") { /* finger rests */ }
      else if (trouble && kind === "wander") {
        wx = Math.max(left, Math.min(left + width, wx + normal() * 14));
        wy = Math.max(30, Math.min(166, wy + normal() * 14));
      } else {
        x += dir * SPEED * dt;
        if (x >= left + width || x <= left) { x = Math.max(left, Math.min(left + width, x)); dir = -dir; index = 1 - index; }
      }
      if (!trouble && before && Math.sign(x - goal.x) !== before && random() < notice) {
        target = goal.x + normal() * STOP_SD; stop = 0;
      }
      p = trouble && kind === "wander" ? { x: wx, y: wy }
        : { x: x + normal() * JITTER, y: heightAt(index, x) + offset + normal() * JITTER };
    }
    const events = coach.step({ t: clock, at: p });
    heard.push(...events);
    events.forEach(use);
    if (events.some(e => e.kind === "handoff")) break;
  }
  return { ok: false, time: clock, heard, lesson, report: coach.report(), memory: coach.memory() };
}

const median = (rows: number[]) => [...rows].sort((a, b) => a - b)[Math.floor(rows.length / 2)] ?? NaN;

it("模擬學生：比較三種教練，且從不洩題", () => {
  const policies = ["adaptive", "fixed", "hint"] as const;
  const table: Record<string, Record<string, string>> = {};
  const leaks = new Set<string>();
  for (const kind of [...ERRORS, "normal"] as Kind[]) for (const policy of policies) {
    const runs = Array.from({ length: 400 }, (_, i) =>
      simulate(kind, Object.values(RESPONDERS)[i % 4], { policy }, 1000 + i));
    for (const run of runs) for (const e of run.heard) {
      if (e.kind !== "correct") for (const words of [e.say ?? "", e.why]) if (leaksAnswer(words, run.lesson)) leaks.add(words);
    }
    const good = runs.filter(run => run.ok);
    table[`${kind} / ${policy}`] = {
      成功: `${(good.length / runs.length * 100).toFixed(1)}%`,
      轉老師: `${(runs.filter(r => r.heard.some(e => e.kind === "handoff")).length / runs.length * 100).toFixed(1)}%`,
      成功者秒數中位: (median(good.map(r => r.time)) / 1000).toFixed(0),
      平均提示: (runs.reduce((sum, r) => sum + r.report.prompts, 0) / runs.length).toFixed(2),
      被打斷: `${(runs.filter(r => r.report.prompts).length / runs.length * 100).toFixed(1)}%`,
    };
  }
  console.table(table);
  expect([...leaks]).toEqual([]);
}, 60_000);

it("模擬學生：連續五題，把對學生的了解帶到下一題", () => {
  const table: Record<string, Record<string, string>> = {};
  const rate: Record<string, number> = {};
  for (const [name, policy, keep] of [
    ["換教法＋記住學生", "adaptive", true], ["換教法、不記住", "adaptive", false], ["固定順序", "fixed", false], ["只有口頭", "hint", false],
  ] as const) {
    const later = [];
    for (let student = 0; student < 400; student++) {
      let memory: CoachMemory | undefined;
      for (let round = 0; round < 5; round++) {
        const run = simulate(ERRORS[student % 5], Object.values(RESPONDERS)[Math.floor(student / 5) % 4],
          { policy, memory: keep ? memory : undefined }, 50_000 + student * 5 + round);
        memory = run.memory;
        if (round) later.push(run);
      }
    }
    const tried = later.flatMap(run => run.report.tried);
    rate[name] = later.filter(run => run.ok).length / later.length;
    table[name] = {
      "第 2–5 題成功": `${(rate[name] * 100).toFixed(1)}%`,
      轉老師: `${(later.filter(run => run.heard.some(e => e.kind === "handoff")).length / later.length * 100).toFixed(1)}%`,
      提示有效率: `${(tried.reduce((n, row) => n + row.helped, 0) / tried.reduce((n, row) => n + row.used, 0) * 100).toFixed(1)}%`,
      平均提示: (later.reduce((n, run) => n + run.report.prompts, 0) / later.length).toFixed(2),
    };
  }
  console.table(table);
  expect(Object.values(rate).every(Number.isFinite)).toBe(true);
}, 60_000);
