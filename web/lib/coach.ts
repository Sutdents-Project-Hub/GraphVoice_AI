// Adaptive coach. Pure and deterministic: time comes only from readings.
// Only `confirm` may look at the goal. Everything before that, including the moment
// the coach speaks and whether it counts a prompt as helpful, uses the finger alone:
// otherwise two students could learn where the crossing is from when it stays quiet.
import { SHEET, toSheet, type FingerReading, type Lesson, type SheetPoint } from "./lesson";

export type CoachEvent = {
  t: number;
  kind: "tone" | "say" | "ask" | "restart" | "handoff" | "correct" | "incorrect";
  say?: string;
  tone?: { hz: number; pan: number };
  // The answers `answer()` accepts for this question. Empty when an open question is withdrawn.
  choices?: ("a" | "b" | "same")[];
  why: string;
};
export type CoachReport = {
  stuckAt: string;
  tried: { strategy: string; used: number; helped: number }[];
  best: string | null;
  prompts: number;
  independent: boolean;
  solved: boolean;
};
export type Strategy = "tone" | "hint" | "split" | "restart";
export type Trouble = "offline" | "wander" | "jump" | "overshoot" | "stuck" | "wrong";
// What the coach has learned about one student. Pass it to the next lesson; it holds no identity.
export type CoachMemory = { overall: [Strategy, Count][]; local: [string, Count][] };
export type CoachOptions = {
  policy?: "adaptive" | "fixed" | "hint";
  toleranceMm?: number;
  memory?: CoachMemory;
};

const STRATEGY: Record<Strategy, string> = { tone: "方向音", hint: "口頭提示", split: "拆小題", restart: "回起點重走" };
const TROUBLE: Record<Trouble, string> = {
  offline: "手指離開線條", wander: "大範圍來回找線", jump: "換到另一條線", overshoot: "整條線來回摸了好幾趟，還沒有決定",
  stuck: "停住不動", wrong: "確認的位置不對",
};
// `jump` is absent: sliding to the other line may be deliberate, so the coach asks instead of guessing.
const OPTIONS: Record<Exclude<Trouble, "jump">, Strategy[]> = {
  offline: ["tone", "hint", "restart"],
  wander: ["tone", "hint", "restart"],
  overshoot: ["hint", "split", "restart"],
  stuck: ["hint", "split", "restart"],
  wrong: ["hint", "split", "restart"],
};
// How much each approach interrupts the student.
const COST: Record<Strategy, number> = { tone: 0.02, hint: 0.08, split: 0.14, restart: 0.18 };
const WINDOW_MS: Record<Exclude<Trouble, "jump">, number> = { offline: 5000, wander: 6000, overshoot: 14000, stuck: 6000, wrong: 25000 };
const TOUCH_MM = 6;
const LEAVE_MM = 9;

export type Count = { used: number; helped: number };
type Pending = { trouble: Exclude<Trouble, "jump">; strategy: Strategy; t: number; until: number; at: SheetPoint; close: number };
type Question = { ends: ("left" | "right" | "here")[]; retried: boolean; t: number; pending: Pending | null };

/** True if a line spoken before the student succeeds could give the answer away. */
export function leaksAnswer(text: string, lesson: Lesson): boolean {
  let rest = text;
  for (const line of lesson.lines) rest = rest.replaceAll(line.name, "");
  rest = rest.replace(/(?:[一二兩三](?=[條次個下端邊])|一(?=[點步定]))/g, "");
  return /[0-9０-９零一二兩三四五六七八九十]/.test(rest) || /就(?:是|在)這|格|公分|公釐|毫米|快到了|很近|接近了/.test(rest);
}

function nearest(point: SheetPoint, p: SheetPoint, q: SheetPoint): SheetPoint {
  const dx = q.x - p.x, dy = q.y - p.y;
  const u = Math.max(0, Math.min(1, ((point.x - p.x) * dx + (point.y - p.y) * dy) / (dx * dx + dy * dy)));
  return { x: p.x + u * dx, y: p.y + u * dy };
}
const gap = (p: SheetPoint, q: SheetPoint) => Math.hypot(p.x - q.x, p.y - q.y);
const clamp = (value: number) => Math.max(-1, Math.min(1, value));

export function createCoach(lesson: Lesson, options: CoachOptions = {}) {
  const policy = options.policy ?? "adaptive";
  const tolerance = options.toleranceMm ?? 8;
  const goal = toSheet(lesson, lesson.goal.x, lesson.goal.y);
  const { left, width } = SHEET.plot;
  const segments = lesson.lines.map(line => [
    toSheet(lesson, line.from, line.m * line.from + line.b), toSheet(lesson, line.to, line.m * line.to + line.b),
  ] as const);
  const heightAt = (index: number, x: number) => {
    const [p, q] = segments[index];
    return p.y + ((x - p.x) / (q.x - p.x)) * (q.y - p.y);
  };

  const local = new Map<string, Count>(options.memory?.local);
  const overall = new Map<Strategy, Count>(options.memory?.overall);
  const session = new Map<Strategy, Count>();
  const fails = new Map<Trouble, Strategy[]>();
  const seen = new Map<Trouble, number>();
  let recent: { t: number; p: SheetPoint; on: boolean; held: boolean }[] = [];
  let now = 0;
  let line = -1;
  let offSince: number | null = null;
  let onSince: number | null = null;
  let still: { t: number; p: SheetPoint } | null = null;
  let end = 0, passes = 0;
  let run: { x: number; t: number } | null = null;
  let jumped: { from: number; x: number; dir: number } | null = null;
  let lost = { since: null as number | null, said: false };
  /** When the finger was last picked up again. Nothing from before that may be scored. */
  let found = 0;
  let pending: Pending | null = null;
  let question: Question | null = null;
  let quietUntil = 0, streak = 0, prompts = 0;
  let solved = false, handed = false;

  const patience = () => 1 + 0.35 * Math.min(streak, 4);
  const count = <K,>(map: Map<K, Count>, key: K) => map.get(key) ?? { used: 0, helped: 0 };

  function track(p: SheetPoint, t: number, repeat: boolean) {
    const distances = segments.map(([a, b]) => gap(p, nearest(p, a, b)));
    const closest = distances[0] <= distances[1] ? 0 : 1;
    const held = line >= 0 && distances[line] <= LEAVE_MM;
    const next = held ? line : distances[closest] <= TOUCH_MM ? closest : -1;
    if (next >= 0) {
      offSince = null;
      onSince ??= t;
      if (next !== line) {
        const previous = jumped && line < 0 ? jumped.from : line;
        const apart = Math.abs(heightAt(0, p.x) - heightAt(1, p.x));
        const inner = p.x > left + 25 && p.x < left + width - 25;
        // Moving between lines is normal comparison. Only a long run that slides over counts.
        jumped = previous >= 0 && previous !== next && run && Math.abs(p.x - run.x) >= 30 && apart > 14 && inner
          ? { from: previous, x: p.x, dir: Math.sign(p.x - run.x) } : null;
        run = { x: p.x, t };
      }
      line = next;
    } else {
      offSince ??= t;
      onSince = null;
      if (line >= 0 && run) jumped = { from: line, x: Number.NaN, dir: 0 };
      if (t - offSince > 1200) { line = -1; jumped = null; }
    }
    if (!still || gap(p, still.p) > 6) still = { t, p };
    // One pass is a run from one end of the raised line to the other.
    const ends = segments[Math.max(line, 0)].map(q => q.x);
    const edge = p.x < Math.min(...ends) + 20 ? -1 : p.x > Math.max(...ends) - 20 ? 1 : 0;
    if (line >= 0 && edge && edge !== end) {
      if (end) passes++;
      end = edge;
    }
    recent.push({ t, p, on: next >= 0, held: repeat });
    recent = recent.filter(row => t - row.t <= 6000);
  }

  function helped(item: Pending, p: SheetPoint, dt: number, t: number): boolean {
    if (item.trouble === "offline") return onSince !== null && t - Math.max(onSince, item.t) >= 800;
    if (item.trouble === "wander") return onSince !== null && t - Math.max(onSince, item.t) >= 1500;
    if (item.trouble === "stuck") return gap(p, item.at) >= 20;
    if (item.trouble !== "overshoot" || t - item.t < 2000) return false;
    // The student stopped sweeping and is working over one stretch, wherever that is.
    const xs = recent.filter(row => t - row.t <= 2000).map(row => row.p.x);
    item.close = line >= 0 && Math.max(...xs) - Math.min(...xs) <= 40 ? item.close + dt : 0;
    return item.close >= 1500;
  }

  function settle(good: boolean) {
    if (!pending) return;
    const { trouble, strategy } = pending;
    const key = `${trouble}:${strategy}`;
    const add = <K,>(map: Map<K, Count>, id: K) => {
      const old = count(map, id);
      map.set(id, { used: old.used + 1, helped: old.helped + Number(good) });
    };
    add(local, key);
    add(overall, strategy);
    add(session, strategy);
    fails.set(trouble, good ? [] : [...(fails.get(trouble) ?? []), strategy]);
    streak = good ? streak + 1 : 0;
    quietUntil = now + (good ? 3000 * patience() : 600);
    pending = null;
    question = null;
  }

  function detect(p: SheetPoint, t: number): Trouble | null {
    const wait = patience();
    const path = recent.reduce((sum, row, i) => sum + (i ? gap(row.p, recent[i - 1].p) : 0), 0);
    const covered = recent.filter(row => row.on).length / recent.length;
    if (t - recent[0].t > 5000 && path > 240 && covered < 0.4) return "wander";
    if (offSince !== null && t - offSince >= 2500 * wait) return "offline";
    if (jumped && line >= 0 && line !== jumped.from && (p.x - jumped.x) * jumped.dir >= 25) return "jump";
    if (passes >= 3) return "overshoot";
    // Same rule everywhere on the sheet, so silence never confirms a position.
    if (still && t - still.t >= 6000 * wait) return "stuck";
    return null;
  }

  function choose(trouble: Exclude<Trouble, "jump">): { strategy: Strategy; why: string } | null {
    const failed = fails.get(trouble) ?? [];
    const open = OPTIONS[trouble];
    if (failed.length >= 4 && (policy !== "adaptive" || new Set(failed).size >= 3)) return null;
    if (policy === "hint") return { strategy: "hint", why: "固定使用口頭提示。" };
    if (policy === "fixed") return { strategy: open[failed.length % open.length], why: "依固定順序提示。" };
    const last = failed.at(-1);
    const barred = last && failed.at(-2) === last ? last : null;
    const score = (strategy: Strategy) => {
      const one = count(local, `${trouble}:${strategy}`), all = count(overall, strategy);
      const wins = one.helped + 0.5 * (all.helped - one.helped);
      const tries = one.used + 0.5 * (all.used - one.used);
      return (1 + wins) / (2 + tries) - COST[strategy] * (1 + 0.5 * Math.min(streak, 4));
    };
    const strategy = open.filter(item => item !== barred).sort((a, b) => score(b) - score(a))[0];
    const past = count(overall, strategy);
    const why = last && last !== strategy ? `${STRATEGY[last]}沒有幫助，改用${STRATEGY[strategy]}。`
      : past.helped ? `${STRATEGY[strategy]}先前對這位學生有效。`
      : `先用打擾較少的${STRATEGY[strategy]}。`;
    return { strategy, why };
  }

  function ask(end: "left" | "right" | "here", why: string): CoachEvent {
    const say = end === "here" ? "先停一下。你現在摸的是哪條線？"
      : `摸兩條線的${end === "left" ? "左" : "右"}端。哪條線比較高？`;
    return { t: now, kind: "ask", say, choices: end === "here" ? ["a", "b"] : ["a", "b", "same"], why };
  }

  function intervene(trouble: Trouble, p: SheetPoint): CoachEvent[] {
    seen.set(trouble, (seen.get(trouble) ?? 0) + 1);
    if (trouble === "jump") {
      prompts++;
      jumped = null;
      question = { ends: ["here"], retried: false, t: now, pending: null };
      return [ask("here", "可能換到另一條線，先問學生是否知道，不直接當成錯誤。")];
    }
    const picked = choose(trouble);
    if (!picked) {
      handed = true;
      return [{ t: now, kind: "handoff", say: "這一步先請老師陪你看。", why: `${TROUBLE[trouble]}，試過的教法都沒有幫助。` }];
    }
    prompts++;
    const { strategy } = picked;
    const why = `${TROUBLE[trouble]}。${picked.why}`;
    const extra = strategy === "restart" ? 5000 : 0;
    pending = { trouble, strategy, t: now, until: now + WINDOW_MS[trouble] + extra, at: p, close: 0 };
    quietUntil = pending.until;
    if (trouble === "overshoot") passes = 2;
    jumped = null;
    still = { t: now, p };
    const near = segments.map(([a, b]) => nearest(p, a, b));
    const target = gap(p, near[0]) <= gap(p, near[1]) ? 0 : 1;
    if (strategy === "tone") {
      // Points to the closest raised line only, never to the crossing.
      const up = (p.y - near[target].y) / 40, across = (near[target].x - p.x) / 40;
      return [{ t: now, kind: "tone", tone: { hz: Math.round(520 * 2 ** clamp(up)), pan: clamp(across) }, why }];
    }
    if (strategy === "split") {
      question = { ends: ["left", "right"], retried: false, t: now, pending };
      return [ask(question.ends[0], why)];
    }
    if (strategy === "restart") {
      return [{ t: now, kind: "restart", say: `手指回到左下角的起點，再從${lesson.lines[0].name}的左端開始。`, why }];
    }
    const say = trouble === "offline" || trouble === "wander"
      ? `${lesson.lines[target].name}在手指的${near[target].y < p.y ? "上" : "下"}方，慢慢移過去找凸線。`
      : trouble === "overshoot" ? "這張圖裡，兩條線會交換上下。放慢一點，留意上面那條線換人的地方。"
      : trouble === "stuck" ? "可以沿著凸線繼續摸。如果想好了，就按確認。"
      : "兩條線都再摸一次，比較它們的上下。";
    return [{ t: now, kind: "say", say, why }];
  }

  return {
    step(reading: FingerReading): CoachEvent[] {
      if (solved || handed) return [];
      const dt = Math.max(0, Math.min(500, reading.t - now));
      now = reading.t;
      // The student is answering; exploring now is expected. Give up if ignored, even with the hand away.
      if (question && now - question.t > 20000) {
        if (question.pending) settle(false);
        question = null;
        quietUntil = now + 3000;
        return [{ t: now, kind: "say", choices: [], say: "這題先放著，繼續沿著線摸。", why: "學生沒有回答小題，不再等待。" }];
      }
      if (!reading.at) {
        lost.since ??= now;
        still = null;
        if (lost.said || now - lost.since < 2500) return [];
        lost.said = true;
        return [{ t: now, kind: "say", say: "看不到手指，請把食指移回圖上。", why: "鏡頭看不到手指，暫停判斷。" }];
      }
      if (lost.since !== null) found = now;
      lost = { since: null, said: false };
      const p = reading.at;
      track(p, now, reading.held ?? false);
      if (question) return [];
      if (pending) {
        if (helped(pending, p, dt, now)) settle(true);
        else if (now >= pending.until) {
          if (pending.trouble === "wrong") pending = null; else settle(false);
        }
      }
      if (now < quietUntil) return [];
      const trouble = detect(p, now);
      return trouble ? intervene(trouble, p) : [];
    },

    answer(choice: "a" | "b" | "same"): CoachEvent[] {
      if (!question) return [];
      const [end] = question.ends;
      const x = end === "left" ? Math.max(segments[0][0].x, segments[1][0].x) : Math.min(segments[0][1].x, segments[1][1].x);
      const difference = heightAt(1, x) - heightAt(0, x);
      if (end === "here") {
        question = null;
        quietUntil = now + 15000;
        const actual = lesson.lines[Math.max(line, 0)];
        return [choice === actual.id
          ? { t: now, kind: "say", say: "對。沿著這條線繼續。", why: "學生知道自己換了線，不必糾正。" }
          : { t: now, kind: "say", say: `你現在摸的是${actual.name}。想回去就慢慢移回來。`, why: "學生沒發現自己換了線，直接告知。" }];
      }
      const truth = Math.abs(difference) < 1 ? "same" : difference > 0 ? "a" : "b";
      if (choice !== truth && !question.retried) {
        question.retried = true;
        question.t = now;
        return [{ ...ask(end, "回答和圖不同，請學生再摸一次。"), say: "再摸一次，先分辨兩條線的觸感，再比上下。" }];
      }
      const item = question.pending!;
      if (choice !== truth) {
        settle(false);
        return [{ t: now, kind: "say", say: "沒關係，先沿著線慢慢摸。", why: "小題答錯，先回到摸線。" }];
      }
      question.ends.shift();
      question.retried = false;
      question.t = now;
      if (question.ends.length) return [ask(question.ends[0], "左端答對，接著比右端。")];
      question = null;
      pending = { ...item, t: now, until: now + WINDOW_MS[item.trouble] };
      quietUntil = pending.until;
      return [{
        t: now, kind: "say", why: "小題答對，讓學生自己推論。",
        say: "對。左右兩端上面的線不同，想想中間發生什麼事，再去找。",
      }];
    },

    confirm(): CoachEvent[] {
      if (solved) return [];
      // Repeats of an old position prove nothing about where the finger is now.
      const rows = recent.filter(row => now - row.t <= 800 && row.t >= found && !row.held);
      const middle = (pick: (p: SheetPoint) => number) =>
        rows.map(row => pick(row.p)).sort((a, b) => a - b)[Math.floor(rows.length / 2)];
      const p = rows.length ? { x: middle(v => v.x), y: middle(v => v.y) } : null;
      if (!p || lost.since !== null || rows.length < 3 || now - rows.at(-1)!.t > 150 || rows.some(row => gap(row.p, p) > 6)) {
        return [{ t: now, kind: "say", say: "手指停穩後，再按確認。", why: "位置還在移動或看不到手指，不判斷對錯。" }];
      }
      if (gap(p, goal) <= tolerance) {
        settle(true);
        solved = true;
        return [{ t: now, kind: "correct", say: "答對了，你找到兩條線交會的地方。", why: "停留位置在容許範圍內。" }];
      }
      if (pending) settle(false);
      const event: CoachEvent = { t: now, kind: "incorrect", say: "這裡還不是交會的地方。", why: TROUBLE.wrong };
      return handed ? [event] : [event, ...intervene("wrong", p)];
    },

    memory(): CoachMemory {
      return { overall: [...overall], local: [...local] };
    },

    report(): CoachReport {
      const tried = [...session].map(([strategy, value]) => ({ strategy: STRATEGY[strategy], ...value }));
      const best = [...tried].filter(row => row.helped).sort((a, b) => b.helped / b.used - a.helped / a.used || b.helped - a.helped)[0];
      const top = [...seen].sort((a, b) => b[1] - a[1])[0];
      return {
        stuckAt: top ? TROUBLE[top[0]] : "沒有卡住", tried, best: best?.strategy ?? null, prompts,
        independent: solved && !handed && prompts === 0, solved,
      };
    },
  };
}
export type Coach = ReturnType<typeof createCoach>;
