import { describe, expect, it } from "vitest";
import { createCoach, leaksAnswer, type CoachEvent } from "../lib/coach";
import { SAMPLE_LESSON as lesson, SHEET, toSheet, type SheetPoint } from "../lib/lesson";

const on = (index: 0 | 1, x: number): SheetPoint => {
  const line = lesson.lines[index];
  return toSheet(lesson, x, line.m * x + line.b);
};
function player(coach = createCoach(lesson)) {
  let t = 0;
  const log: CoachEvent[] = [];
  const at = (p: SheetPoint | null) => { t += 100; const out = coach.step({ t, at: p }); log.push(...out); return out; };
  return {
    coach, log, at,
    hold(p: SheetPoint | null, ms: number) { for (let i = 0; i < ms / 100; i++) at(p); },
    trace(index: 0 | 1, from: number, to: number, ms: number) {
      for (let i = 0; i <= ms / 100; i++) at(on(index, from + (to - from) * i / (ms / 100)));
    },
  };
}
const off = (x: number): SheetPoint => ({ ...on(0, x), y: on(0, x).y - 60 });

// Line A stays put; line B is moved so the crossing sits elsewhere. The finger only touches line A.
const crossingAt = (x: number) => {
  const [a, b] = lesson.lines;
  return { ...lesson, lines: [a, { ...b, m: -0.5, b: a.m * x + a.b + 0.5 * x }] as typeof lesson.lines,
    goal: { kind: "intersection" as const, x, y: a.m * x + a.b } };
};

describe("教練", () => {
  it.each(["adaptive", "fixed", "hint"] as const)("只移動交點、手指軌跡不變時，開口的時間和內容都相同（%s）", policy => {
    const events = [1.5, 2.5, 3.5, 4.5].map(x => {
      const p = player(createCoach(crossingAt(x), { policy }));
      for (let pass = 0; pass < 5; pass++) p.trace(0, pass % 2 ? 6 : 0, pass % 2 ? 0 : 6, 5000);
      // Work slowly over a stretch that holds the crossing in one lesson only, then stop there.
      for (let i = 0; i < 4; i++) p.trace(0, i % 2 ? 2.8 : 2.2, i % 2 ? 2.2 : 2.8, 1500);
      p.hold(on(0, 2.5), 15000);
      p.trace(0, 2.5, 6, 3000);
      p.trace(0, 6, 0, 5000);
      return { log: p.log, report: p.coach.report() };
    });
    expect(events[0].log.length).toBeGreaterThan(1);
    for (const other of events.slice(1)) expect(other).toEqual(events[0]);
  });

  it("小題沒有回答時通知頁面收掉選項", () => {
    const p = player(createCoach(lesson, { policy: "fixed" }));
    p.hold(on(0, 1), 1000);
    p.coach.confirm();
    p.hold(on(0, 1), 1000);
    expect(p.coach.confirm()[1]).toMatchObject({ kind: "ask" });
    p.log.length = 0;
    p.hold(on(0, 1), 21000);
    expect(p.log[0]).toMatchObject({ kind: "say", choices: [], say: expect.stringContaining("先放著") });
    expect(p.coach.answer("a")).toEqual([]);
  });

  it("正常摸完兩條線、比較後確認，全程不打擾", () => {
    const p = player();
    p.trace(0, 0, 6, 6000);
    p.trace(1, 6, 3, 4000);
    p.hold(on(0, 3), 1500);
    expect(p.log).toEqual([]);
    expect(p.coach.confirm()[0].kind).toBe("correct");
    expect(p.coach.report()).toMatchObject({ solved: true, independent: true, prompts: 0 });
  });

  it("停在交點和停在別處，教練的反應完全相同", () => {
    const events = [1, 3, 5].map(x => { const p = player(); p.trace(0, 0, x, 3000); p.hold(on(0, x), 9000); return p.log.map(e => [e.kind, e.say]); });
    expect(events[0].length).toBeGreaterThan(0);
    expect(events[1]).toEqual(events[0]);
    expect(events[2]).toEqual(events[0]);
  });

  it("來回摸了好幾趟時，只在線的端點開口", () => {
    const p = player();
    let spoke: number | undefined;
    for (let pass = 0; pass < 6 && spoke === undefined; pass++) {
      for (let i = 0; i <= 50; i++) {
        const x = (pass % 2 ? 50 - i : i) * 6 / 50;
        if (p.at(on(0, x)).length) { spoke = on(0, x).x; break; }
      }
    }
    expect(spoke).toBeDefined();
    expect(Math.min(spoke! - SHEET.plot.left, SHEET.plot.left + SHEET.plot.width - spoke!)).toBeLessThan(20);
  });

  it("同一種教法連續兩次無效就換，都無效才請老師", () => {
    const p = player();
    p.trace(0, 0, 1, 1000);
    p.hold(off(1), 60000);
    const kinds = p.log.map(e => e.kind);
    for (let i = 2; i < kinds.length; i++) expect(new Set(kinds.slice(i - 2, i + 1)).size).toBeGreaterThan(1);
    expect(kinds.at(-1)).toBe("handoff");
    expect(new Set(kinds).size).toBeGreaterThanOrEqual(4);
  });

  it("對學生有效的教法，下次會優先使用", () => {
    const p = player();
    for (let round = 0; round < 4; round++) {
      p.trace(0, 1, 2, 1000);
      for (let i = 0; i < 400; i++) {
        const out = p.at(off(2));
        if (out.some(e => e.kind === "say")) break;
      }
      p.trace(0, 2, 3, 6000);
    }
    const tried = Object.fromEntries(p.coach.report().tried.map(row => [row.strategy, row]));
    expect(p.coach.report().best).toBe("口頭提示");
    expect(tried["口頭提示"].helped).toBe(4);
    expect(tried["方向音"].used).toBeLessThan(4);
  });

  it("拆小題核對左右端高低，答錯先重問", () => {
    const p = player(createCoach(lesson, { policy: "fixed" }));
    p.hold(on(0, 1), 1000);
    p.coach.confirm();
    p.hold(on(0, 1), 1000);
    expect(p.coach.confirm()[1]).toMatchObject({ kind: "ask" });
    expect(p.coach.answer("a")[0].say).toContain("再摸一次");
    expect(p.coach.answer("b")[0]).toMatchObject({ kind: "ask" });
    expect(p.coach.answer("a")[0]).toMatchObject({ kind: "say" });
    expect(p.coach.answer("a")).toEqual([]);
  });

  it("從一條線滑到另一條線時先問，不當成錯誤", () => {
    const p = player();
    p.trace(0, 0, 1.2, 2000);
    p.trace(1, 1.2, 2.4, 2000);
    expect(p.log).toMatchObject([{ kind: "ask" }]);
    expect(p.coach.answer("a")[0].say).toContain("線 B");
    expect(p.coach.report().tried).toEqual([]);
  });

  it("手指消失或還在移動時不判對錯", () => {
    const p = player();
    p.trace(0, 0, 6, 3000);
    expect(p.coach.confirm()[0].say).toContain("停穩");
    p.hold(on(0, 3), 1000);
    p.hold(null, 3000);
    expect(p.log.at(-1)!.say).toContain("看不到手指");
    expect(p.coach.confirm()[0].say).toContain("停穩");
  });

  it("把手移開也會放棄小題", () => {
    const p = player(createCoach(lesson, { policy: "fixed" }));
    for (let i = 0; i < 2; i++) { p.hold(on(0, 1), 1000); p.coach.confirm(); }
    p.log.length = 0;
    p.hold(null, 24000);
    expect(p.log.some(event => event.choices?.length === 0)).toBe(true);
    expect(p.coach.answer("a")).toEqual([]);
  });

  it("鏡頭每秒只有三格時，手指停穩仍能確認", () => {
    const coach = createCoach(lesson);
    for (let t = 0; t <= 3500; t += 350) coach.step({ t, at: on(0, 3) });
    expect(coach.confirm()[0].kind).toBe("correct");
  });

  it("換成另一種操作後，不拿先前的位置計分", () => {
    const coach = createCoach(lesson), goal = on(0, 3);
    let t = 0;
    for (; t <= 1200; t += 50) coach.step({ t, at: goal });
    coach.step({ t: (t += 50), at: null });
    coach.step({ t: (t += 33), at: { x: goal.x + 12, y: goal.y } });
    expect(coach.confirm()[0].say).toContain("停穩");
    for (let i = 0; i < 6; i++) coach.step({ t: (t += 33), at: { x: goal.x + 12, y: goal.y } });
    expect(coach.confirm()[0].kind).toBe("incorrect");
  });

  it("只用新量到的位置計分，重複的舊位置不算", () => {
    const at = on(0, 3);
    const run = (held: (i: number) => boolean) => {
      const coach = createCoach(lesson);
      for (let i = 0; i <= 12; i++) coach.step({ t: i * 100, at, held: held(i) });
      return coach.confirm()[0];
    };
    expect(run(() => false).kind).toBe("correct");
    expect(run(i => i % 3 === 1).kind).toBe("correct");
    expect(run(i => i > 8).say).toContain("停穩");
    expect(run(i => i > 10).say).toContain("停穩");
    expect(run(i => i !== 6).say).toContain("停穩");
  });

  it("洩題檢查擋下數字、中文數字與位置暗示", () => {
    for (const text of ["交點在 3", "往右三格", "x 是二", "就是這裡", "快到了"]) expect(leaksAnswer(text, lesson)).toBe(true);
    for (const text of ["兩條線都再摸一次", "線 A在手指的上方"]) expect(leaksAnswer(text, lesson)).toBe(false);
  });
});
