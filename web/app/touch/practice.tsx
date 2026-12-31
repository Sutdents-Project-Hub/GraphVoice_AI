"use client";

import Link from "next/link";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { createCoach, type Coach, type CoachEvent, type CoachMemory, type CoachReport } from "@/lib/coach";
import { feels, type FingerReading, type Lesson, type SheetPoint } from "@/lib/lesson";
import { Icon } from "../icons";
import { Board, type BoardHandle, type Pin } from "./board";
import { loadTracker, type HandTracker, type TrackerStatus } from "./engine";
import { DoubtView, Intake, type Doubt, type Made } from "./intake";
import { LESSONS } from "./lessons";
import { Live, type LiveHandle } from "./live";
import { createVoice, type Voice } from "./sound";
import styles from "./touch.module.css";

type Phase = "ready" | "practicing" | "done";
type Method = "watch" | "tone" | "say" | "ask" | "restart" | "handoff";
type Source = "camera" | "pointer";
type Choice = "a" | "b" | "same";
type Note = { id: number; method: Method; why: string };

// Least to most help. The coach decides; this list only shows where it is.
const METHODS: { id: Method; name: string; detail: string }[] = [
  { id: "watch", name: "安靜觀察", detail: "不打擾，看手指怎麼走" },
  { id: "tone", name: "方向音", detail: "用左右和高低音帶回來" },
  { id: "say", name: "口頭提示", detail: "提醒可以摸哪裡" },
  { id: "ask", name: "拆小題", detail: "先回答比較簡單的問題" },
  { id: "restart", name: "回起點重走", detail: "從最左邊重新摸一次" },
  { id: "handoff", name: "請老師", detail: "停下來，不再加提示" },
];
const TRACKER_TEXT: Record<TrackerStatus, string> = {
  loading: "正在準備鏡頭…",
  need_markers: "請把整張圖放進畫面，下方多留一個手掌的空間。",
  place_finger: "圖已對準。把食指放在左下角的圓圈上，停一秒。",
  tracking: "看得到手指。",
  finger_lost: "看不到手指。把食指放回剛才的地方。",
  moved: "圖被移動了，正在重新對準。",
  slow: "這台裝置處理鏡頭太慢，改用觸控。",
  error: "鏡頭無法使用，改用觸控。",
};
// Setup steps a learner has to hear. A finger that briefly vanishes is announced by the coach.
const TRACKER_SAY: Partial<Record<TrackerStatus, string>> = {
  place_finger: "圖對準了。把食指放在左下角的圓圈上，停一下。",
  tracking: "沿著凸線往右摸。聽到提示音，高音往上找，低音往下找。找到兩條線相交的地方，就按「我找到了」或 Enter 鍵。",
  moved: "圖被移動了。手先離開，等一下再開始。",
};
// A learner cannot see that nothing is happening, so a step that takes too long is spoken again.
const TRACKER_WAIT: Partial<Record<TrackerStatus, [number, string]>> = {
  loading: [15000, "鏡頭還在準備。也可以按停止，改用觸控練習。"],
  need_markers: [7000, "鏡頭還沒看到整張圖。請老師調整鏡頭，讓左右兩邊的黑色方塊都進到畫面，並關閉鏡像。"],
  place_finger: [12000, "把食指放在左下角的圓圈上，停一下。一直找不到的話，可以按停止，改用觸控練習。"],
};
const RELOCK_MS = 1200;
const PLAY_MS = 5000;
const TICK_MS = 33;
const QUIET_MS = 5000;
const HUM_MS = 1200;

const named = ({ name }: { name: string }) => /\w$/.test(name) ? `${name} ` : name;
const byTouch = ({ lines: [a, b] }: Lesson) =>
  `把手指放在圖的左邊，沿著線往右摸。摸到${named(a)}會聽到低音，摸到${named(b)}會聽到高音。離開線以後有提示音，高音往上找，低音往下找。找到兩條線相交的地方，就按「我找到了」。`;

export default function Practice() {
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState<Phase>("ready");
  const [source, setSource] = useState<Source>("camera");
  const [busy, setBusy] = useState(false);
  const [covered, setCovered] = useState(false);
  const [caption, setCaption] = useState("");
  const [silent, setSilent] = useState(false);
  const [question, setQuestion] = useState<Choice[] | null>(null);
  const [method, setMethod] = useState<Method>("watch");
  const [notes, setNotes] = useState<Note[]>([]);
  const [pins, setPins] = useState<Pin[]>([]);
  /** What worked for this learner so far. Kept in this tab only. */
  const [memory, setMemory] = useState<CoachMemory>();
  const [report, setReport] = useState<CoachReport>();
  const [tracker, setTracker] = useState<TrackerStatus>("loading");

  const [made, setMade] = useState<Made | null>(null);
  const [doubt, setDoubt] = useState<Doubt | null>(null);

  const lessons = made ? [...LESSONS, made.lesson] : LESSONS;
  const lesson = lessons[index];
  const own = made !== null && index === LESSONS.length;
  const sheet = own ? made.sheet : `/sheets/${lesson.id}.svg`;
  const board = useRef<BoardHandle>(null);
  const video = useRef<HTMLVideoElement>(null);
  const coach = useRef<Coach | null>(null);
  const voice = useRef<Voice | null>(null);
  const hand = useRef<HandTracker | null>(null);
  const live = useRef<LiveHandle>(null);
  /** Held here rather than read from the video, which is already gone when the page is left. */
  const camera = useRef<MediaStream | null>(null);
  const waiting = useRef<number | undefined>(undefined);
  const movedAt = useRef(0);
  const texture = useRef("");
  const told = useRef(new Set<TrackerStatus>());
  const at = useRef<SheetPoint | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const next = useRef<HTMLButtonElement>(null);
  const asked = useRef<Choice[] | null>(null);
  const prompts = useRef(0);
  const touched = useRef(false);
  /** When the marker may slide back to "watching"; 0 while already there. */
  const quietAt = useRef(0);
  const serial = useRef(0);
  const run = useRef(0);

  const halt = useCallback(() => {
    run.current += 1;
    window.clearInterval(timer.current);
    window.clearInterval(waiting.current);
    camera.current?.getTracks().forEach(track => track.stop());
    camera.current = null;
    voice.current?.hum([]);
    hand.current?.dispose();
    hand.current = null;
    if (video.current) video.current.srcObject = null;
  }, []);

  useEffect(() => {
    voice.current = createVoice();
    return () => {
      halt();
      voice.current?.stop();
      // Next keeps a page's state after leaving it; the practice itself is over.
      asked.current = null;
      setQuestion(null);
      setCaption("");
      setPhase(now => now === "practicing" ? "ready" : now);
    };
  }, [halt]);

  const speak = useCallback((text: string) => {
    setCaption(text);
    void voice.current?.say(text).then(spoken => setSilent(!spoken));
  }, []);

  const ask = useCallback((value: Choice[] | null) => {
    asked.current = value;
    setQuestion(value);
  }, []);

  const handle = useCallback((events: CoachEvent[]) => {
    if (!events.length || !coach.current) return;
    const said = events.flatMap(event => event.say ?? []).join("");
    if (said) speak(said);
    const state = coach.current.report();
    for (const event of events) {
      if (event.tone) voice.current?.tone(event.tone.hz, event.tone.pan);
      if (event.choices) ask(event.choices.length ? event.choices : null);
      if (event.kind === "correct" || event.kind === "incorrect") continue;
      // Remarks such as "hold still first" are not a teaching move, so they leave the marker alone.
      if (state.prompts === prompts.current && event.kind !== "handoff") continue;
      const id = ++serial.current;
      const { kind, why } = event;
      setMethod(kind);
      setNotes(list => [{ id, method: kind, why }, ...list].slice(0, 12));
      if (at.current) {
        const pin = { ...at.current, id };
        setPins(list => [...list, pin]);
      }
      quietAt.current = performance.now() + QUIET_MS;
    }
    prompts.current = state.prompts;
    if (events.some(event => event.kind === "correct" || event.kind === "handoff")) {
      setReport(state);
      setMemory(coach.current.memory());
      ask(null);
      setPhase("done");
      halt();
    }
  }, [ask, halt, speak]);

  const read = useCallback((reading: FingerReading) => {
    // Nothing to judge until the learner first touches the sheet.
    if (!coach.current || (!at.current && !reading.at && !touched.current)) return;
    touched.current = true;
    at.current = reading.at;
    board.current?.move(reading.at);
    handle(coach.current.step(reading));
    if (quietAt.current && !asked.current && performance.now() > quietAt.current) {
      quietAt.current = 0;
      setMethod("watch");
    }
  }, [handle]);

  /** Readings from the screen keep coming while the finger rests, so the coach can notice a pause. */
  const watch = useCallback((item: Lesson) => {
    timer.current = window.setInterval(() => {
      const now = performance.now();
      read({ t: now, at: at.current });
      voice.current?.hum(at.current && now - movedAt.current < HUM_MS ? feels(item, at.current) : []);
    }, TICK_MS);
  }, [read]);

  const follow = useCallback((status: TrackerStatus) => {
    setTracker(status);
    window.clearInterval(waiting.current);
    const wait = TRACKER_WAIT[status];
    if (wait) waiting.current = window.setInterval(() => speak(wait[1]), wait[0]);
    if (status === "moved") {
      told.current.clear();
      const token = run.current;
      window.setTimeout(() => { if (token === run.current) hand.current?.relock(); }, RELOCK_MS);
    }
    const line = TRACKER_SAY[status];
    if (status === "finger_lost" || status === "need_markers") told.current.delete("place_finger");
    // Each step once per alignment, so a flickering status cannot talk over the coach.
    if (!line) return;
    if (told.current.has(status)) {
      if (status === "tracking" && told.current.delete("place_finger")) speak("找到手指了，繼續摸。");
      return;
    }
    told.current.add(status);
    if (status === "tracking") told.current.delete("place_finger");
    speak(status === "tracking" ? `找到手指了。${texture.current}${line}` : line);
  }, [speak]);

  async function openCamera(token: number, item: Lesson, retry = true) {
    told.current.clear();
    follow("loading");
    // The coach must not score a position from before the interruption.
    const lose = () => {
      halt();
      at.current = null;
      if (coach.current?.step({ t: performance.now(), at: null }).some(event => event.choices)) ask(null);
    };
    // Whatever goes wrong with the camera, the lesson goes on by touch.
    const fall = (reason = TRACKER_TEXT.error) => {
      if (token !== run.current) return;
      lose();
      setSource("pointer");
      speak(reason + byTouch(item));
      watch(item);
    };
    // A camera that worked and then froze or was unplugged gets one more chance.
    const again = () => {
      if (token !== run.current) return;
      if (!retry) return fall();
      lose();
      speak("鏡頭畫面停住了，正在重開。");
      void openCamera(run.current, item, false);
    };
    if (!("requestVideoFrameCallback" in HTMLVideoElement.prototype)) return fall();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "environment" }, audio: false,
      });
      if (token !== run.current || !video.current) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      camera.current = stream;
      stream.getVideoTracks()[0].onended = again;
      video.current.srcObject = stream;
      // A frozen camera never starts playing.
      const playing = Promise.race([video.current.play(), new Promise((_, reject) => window.setTimeout(reject, PLAY_MS))]);
      const [create] = await Promise.all([loadTracker(), playing]);
      if (token !== run.current) return;
      const opened = await create({
        video: video.current, onReading: read, onFrame: frame => live.current?.draw(frame),
        onStatus: status => {
          if (status === "error") (hand.current ? again : fall)();
          else if (status === "slow") fall(TRACKER_TEXT.slow);
          else if (token === run.current) follow(status);
        },
      });
      if (token !== run.current) return opened.dispose();
      hand.current = opened;
      opened.start();
    } catch {
      fall();
    }
  }

  function start(nextIndex = index, by: Source = source) {
    const item = lessons[nextIndex];
    halt();
    voice.current?.unlock();
    coach.current = createCoach(item, { memory });
    at.current = null;
    touched.current = false;
    prompts.current = 0;
    quietAt.current = 0;
    board.current?.clear();
    live.current?.clear();
    setIndex(nextIndex);
    setSource(by);
    setMethod("watch");
    setNotes([]);
    setPins([]);
    setReport(undefined);
    showDoubt(null);
    ask(null);
    setPhase("practicing");
    board.current?.focus();
    if (by === "camera") {
      // Ropes feel alike; the raised sheets print the first line solid and the second one dashed.
      texture.current = nextIndex === LESSONS.length && !made?.sheet ? ""
        : `${named(item.lines[0])}摸起來是連續的，${named(item.lines[1])}是一段一段的。`;
      speak("正在開啟鏡頭，請稍等。");
      void openCamera(run.current, item);
      return;
    }
    speak(byTouch(item));
    watch(item);
  }

  function choose(nextIndex: number) {
    showDoubt(null);
    setIndex(nextIndex);
    setPhase("ready");
    setPins([]);
    setReport(undefined);
    setCaption("");
    board.current?.clear();
  }

  function showDoubt(next: Doubt | null) {
    if (doubt) URL.revokeObjectURL(doubt.url);
    setDoubt(next);
    // Called whenever a new picture comes in, so the last picture's verdict must not linger.
    setCaption("");
  }

  function accept(next: Made) {
    halt();
    if (made?.sheet) URL.revokeObjectURL(made.sheet);
    setMade(next);
    choose(LESSONS.length);
    setCaption(next.note);
  }

  function stop() {
    halt();
    voice.current?.stop();
    ask(null);
    setCaption("");
    setPhase("ready");
  }

  function forget() {
    setMemory(undefined);
    setReport(undefined);
    setNotes([]);
    setPins([]);
    setCaption("");
    board.current?.clear();
    setPhase("ready");
  }

  const reply = useCallback((choice: Choice) => {
    if (!coach.current) return;
    const events = coach.current.answer(choice);
    if (!events.some(event => event.kind === "ask")) ask(null);
    quietAt.current = performance.now() + QUIET_MS;
    handle(events);
  }, [ask, handle]);

  const confirm = useCallback(() => {
    if (coach.current) handle(coach.current.confirm());
  }, [handle]);

  useEffect(() => {
    if (phase !== "practicing") return;
    function onKey(event: globalThis.KeyboardEvent) {
      if (event.repeat || event.metaKey || event.ctrlKey || event.altKey) return;
      const onButton = event.target instanceof HTMLElement && event.target.closest("button, a, input, select");
      const key = event.key.toLowerCase();
      if (key === "r" && caption) speak(caption);
      else if (question) {
        const choice = question.find(item => item[0] === key);
        if (choice) reply(choice);
      } else if (key === "enter" && !onButton) {
        event.preventDefault();
        confirm();
      }
    }
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [caption, confirm, phase, question, reply, speak]);

  // The control row swaps its buttons, so focus must not fall back to the page.
  useEffect(() => {
    if (phase === "done") next.current?.focus({ preventScroll: true });
    else if (phase === "practicing" && document.activeElement === document.body) board.current?.focus();
  }, [phase, question]);

  const practicing = phase === "practicing";
  const hidden = covered && phase !== "done";
  const filming = practicing && source === "camera";

  return (
    <main className={styles.page}>
      <header className={styles.top}>
        <Link className={styles.home} href="/"><Icon name="chart" />GraphVoice</Link>
        <h1>用手找出兩條線相交的地方</h1>
      </header>

      <section className={styles.stage} aria-label="練習" data-live={filming || undefined}>
        <Live handle={live} video={video} lesson={lesson} covered={hidden} active={filming} />
        {filming && <p className={styles.status}>{TRACKER_TEXT[tracker]}</p>}
        {doubt ? <DoubtView doubt={doubt} onClose={() => showDoubt(null)} />
          : <Board handle={board} lesson={lesson} covered={hidden} pins={pins}
            active={practicing && source === "pointer"} onPoint={point => { at.current = point; movedAt.current = performance.now(); }} />}
        <p id="touch-keys" className="visually-hidden">方向鍵移動，按住 Shift 移動較快，Enter 確認位置，R 重聽上一句。回答小題時按 A、B，一樣高按 S。在螢幕上摸到{lesson.lines[0].name}會聽到低音，摸到{lesson.lines[1].name}會聽到高音。</p>
        {/* During practice the page speaks for itself; before that, a screen reader has to. */}
        {!doubt && <p className={styles.caption} aria-live={silent ? "assertive" : phase === "ready" ? "polite" : "off"} data-empty={!caption || undefined}>
          {caption || "把凸線圖放在鏡頭下，按「開始練習」。走偏時用聲音帶你回來，不會先說答案。"}
        </p>}
        {silent && practicing && <p className={styles.note}>這台裝置沒有繁體中文語音，提示改用文字顯示。</p>}

        {!doubt && <div className={styles.controls}>
          {question ? <Fragment key="question">
            {question.map(choice => {
              const name = lesson.lines.find(line => line.id === choice)?.name;
              return <button key={choice} type="button" className={name ? styles.primary : undefined} onClick={() => reply(choice)}>
                {!name ? "一樣高" : question.includes("same") ? `${name}比較高` : name}
              </button>;
            })}
            <button type="button" onClick={stop}><Icon name="stop" />停止</button>
          </Fragment> : practicing ? <Fragment key="practice">
            <button type="button" className={styles.primary} onClick={confirm}><Icon name="check" />我找到了</button>
            <button type="button" onClick={() => speak(caption)}><Icon name="play" />重聽</button>
            <button type="button" onClick={stop}><Icon name="stop" />停止</button>
          </Fragment> : <Fragment key="start">
            <button ref={next} type="button" className={styles.primary} disabled={busy}
              onClick={() => phase === "done" ? start((index + 1) % lessons.length) : start(index, "camera")}>
              <Icon name={phase === "done" ? "right" : "play"} />{phase === "done" ? "下一題" : "開始練習"}
            </button>
            {phase === "done" ? <button type="button" disabled={busy} onClick={() => start()}>同一題再走一次</button>
              : <button type="button" disabled={busy} onClick={() => start(index, "pointer")}>沒有鏡頭，用觸控練習</button>}
          </Fragment>}
        </div>}

        <fieldset className={styles.options} disabled={practicing || busy}>
          <legend className="visually-hidden">練習設定</legend>
          <label>題目
            <select value={index} onChange={event => choose(Number(event.target.value))}>
              {lessons.map((item, key) => <option key={key} value={key}>{key === LESSONS.length ? "老師出的題" : item.title}</option>)}
            </select>
          </label>
          <label className={styles.check}>
            <input type="checkbox" checked={covered} onChange={event => setCovered(event.target.checked)} />
            蓋住圖，只靠聲音和觸覺
          </label>
          {sheet && <a href={sheet} target="_blank" rel="noreferrer">列印凸線圖</a>}
          {memory && <button type="button" onClick={forget}>換一位學生</button>}
        </fieldset>
        <Intake disabled={practicing} busy={busy} onBusy={setBusy} onMade={accept} onDoubt={showDoubt} />
      </section>

      <aside className={styles.teacher} aria-label="老師看的">
        <h2>{phase === "done" ? "這次的練習紀錄" : "現在怎麼教"}</h2>
        {phase === "done" && report ? <Summary report={report} /> : (
          <ol className={styles.methods} style={{ "--at": METHODS.findIndex(item => item.id === method) } as React.CSSProperties}>
            {METHODS.map(item => (
              <li key={item.id} aria-current={practicing && item.id === method ? "step" : undefined}>
                <strong>{item.name}</strong><span>{item.detail}</span>
              </li>
            ))}
          </ol>
        )}
        {practicing && memory && <p className={styles.memory}>記得這位學生前面的練習，會先用有效的教法。</p>}
        <h3>換教法的原因</h3>
        {notes.length ? (
          <ol className={styles.notes}>
            {notes.map(note => (
              <li key={note.id}><strong>{METHODS.find(item => item.id === note.method)!.name}</strong>{note.why}</li>
            ))}
          </ol>
        ) : <p className={styles.note}>學生走得順就不插手。需要幫忙時，這裡會寫出原因。</p>}
      </aside>
    </main>
  );
}

function Summary({ report }: { report: CoachReport }) {
  return (
    <div className={styles.summary}>
      <p className={styles.result}>
        {!report.solved ? "這題需要老師一起看" : report.independent ? "沒有用提示，自己找到了" : `用了 ${report.prompts} 次提示後找到`}
      </p>
      <dl>
        <div><dt>卡在哪裡</dt><dd>{report.stuckAt}</dd></div>
        {report.best && <div><dt>這次最有幫助的教法</dt><dd>{report.best}</dd></div>}
      </dl>
      {report.tried.length > 0 && (
        <table>
          <thead><tr><th scope="col">教法</th><th scope="col">用過</th><th scope="col">有幫助</th></tr></thead>
          <tbody>{report.tried.map(row => (
            <tr key={row.strategy}><th scope="row">{row.strategy}</th><td>{row.used}</td><td>{row.helped}</td></tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}
