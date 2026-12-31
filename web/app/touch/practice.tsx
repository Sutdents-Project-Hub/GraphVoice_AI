"use client";

import Link from "next/link";
import { Fragment, useCallback, useEffect, useRef, useState } from "react";
import { createCoach, type Coach, type CoachEvent, type CoachMemory, type CoachReport } from "@/lib/coach";
import type { FingerReading, SheetPoint } from "@/lib/lesson";
import { Icon } from "../icons";
import { Board, type BoardHandle, type Pin } from "./board";
import { loadTracker, type HandTracker, type TrackerFrame, type TrackerStatus } from "./engine";
import { DoubtView, Intake, type Doubt, type Made } from "./intake";
import { LESSONS } from "./lessons";
import { createVoice, type Voice } from "./sound";
import styles from "./touch.module.css";

type Phase = "ready" | "practicing" | "done";
type Method = "watch" | "tone" | "say" | "ask" | "restart" | "handoff";
type Question = "end" | "here";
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
  error: "鏡頭無法使用，請改用觸控或滑鼠。",
};
// Setup steps a learner has to hear. A finger that briefly vanishes is announced by the coach.
const TRACKER_SAY: Partial<Record<TrackerStatus, string>> = {
  place_finger: "圖對準了。把食指放在左下角的圓圈上，停一下。",
  tracking: "找到手指了。沿著凸線往右摸。聽到提示音，高音往上找，低音往下找。找到兩條線相交的地方，就按 Enter 鍵。",
  moved: "圖被移動了。手先離開，等一下再開始。",
  error: "鏡頭無法使用，請改用觸控或滑鼠。",
};
const RELOCK_MS = 1200;
const TICK_MS = 33;
const QUIET_MS = 5000;

export default function Practice() {
  const [index, setIndex] = useState(0);
  const [phase, setPhase] = useState<Phase>("ready");
  const [source, setSource] = useState<"pointer" | "camera">("pointer");
  const [covered, setCovered] = useState(false);
  const [caption, setCaption] = useState("");
  const [silent, setSilent] = useState(false);
  const [question, setQuestion] = useState<Question | null>(null);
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
  const tip = useRef<HTMLSpanElement>(null);
  const told = useRef(new Set<TrackerStatus>());
  const at = useRef<SheetPoint | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const next = useRef<HTMLButtonElement>(null);
  const asked = useRef<Question | null>(null);
  const prompts = useRef(0);
  const touched = useRef(false);
  /** When the marker may slide back to "watching"; 0 while already there. */
  const quietAt = useRef(0);
  const serial = useRef(0);
  const run = useRef(0);

  const halt = useCallback(() => {
    run.current += 1;
    window.clearInterval(timer.current);
    hand.current?.dispose();
    hand.current = null;
    const stream = video.current?.srcObject;
    if (stream instanceof MediaStream) stream.getTracks().forEach(track => track.stop());
    if (video.current) video.current.srcObject = null;
  }, []);

  useEffect(() => {
    voice.current = createVoice();
    return () => {
      halt();
      voice.current?.stop();
    };
  }, [halt]);

  const speak = useCallback((text: string) => {
    setCaption(text);
    void voice.current?.say(text).then(spoken => setSilent(!spoken));
  }, []);

  const ask = useCallback((value: Question | null) => {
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
      if (event.kind === "ask") {
        // A repeated question keeps its choices; only a new one names what to compare.
        ask(event.say?.includes("現在摸的是哪條線") ? "here" : event.say?.includes("比較高") ? "end" : asked.current ?? "end");
      }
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

  const follow = useCallback((status: TrackerStatus) => {
    setTracker(status);
    if (status === "moved") {
      told.current.clear();
      const token = run.current;
      window.setTimeout(() => { if (token === run.current) hand.current?.relock(); }, RELOCK_MS);
    }
    const line = TRACKER_SAY[status];
    if (status === "finger_lost") told.current.delete("place_finger");
    // Each step once per alignment, so a flickering status cannot talk over the coach.
    if (!line || told.current.has(status)) return;
    told.current.add(status);
    speak(line);
  }, [speak]);

  const mark = useCallback((frame: TrackerFrame) => {
    const view = video.current;
    if (!tip.current || !view?.videoWidth) return;
    tip.current.hidden = !frame.tip;
    if (!frame.tip) return;
    tip.current.style.left = `${frame.tip.x / view.videoWidth * 100}%`;
    tip.current.style.top = `${frame.tip.y / view.videoHeight * 100}%`;
  }, []);

  async function openCamera(token: number) {
    setTracker("loading");
    told.current.clear();
    try {
      const [create, stream] = await Promise.all([
        loadTracker(),
        navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 1280 }, height: { ideal: 720 }, facingMode: "environment" }, audio: false,
        }),
      ]);
      if (token !== run.current || !video.current) {
        stream.getTracks().forEach(track => track.stop());
        return;
      }
      video.current.srcObject = stream;
      await video.current.play();
      const opened = await create({ video: video.current, onReading: read, onStatus: follow, onFrame: mark });
      if (token !== run.current) return opened.dispose();
      hand.current = opened;
      opened.start();
    } catch {
      if (token !== run.current) return;
      halt();
      follow("error");
    }
  }

  function start(nextIndex = index) {
    halt();
    voice.current?.unlock();
    coach.current = createCoach(lessons[nextIndex], { memory });
    at.current = null;
    touched.current = false;
    prompts.current = 0;
    quietAt.current = 0;
    board.current?.clear();
    setIndex(nextIndex);
    setMethod("watch");
    setNotes([]);
    setPins([]);
    setReport(undefined);
    showDoubt(null);
    ask(null);
    setPhase("practicing");
    board.current?.focus();
    if (source === "camera") {
      speak("正在開啟鏡頭，請稍等。");
      void openCamera(run.current);
      return;
    }
    speak("把手指放在圖的左邊，沿著凸線往右摸。聽到提示音，高音往上找，低音往下找。找到兩條線相交的地方，就按「我找到了」。");
    // Readings keep coming while the finger rests, so the coach can notice a pause.
    timer.current = window.setInterval(() => read({ t: performance.now(), at: at.current }), TICK_MS);
  }

  function choose(nextIndex: number) {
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
  }

  function accept(next: Made) {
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

  const reply = useCallback((choice: "a" | "b" | "same") => {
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
        if (key === "a" || key === "b") reply(key);
        else if (key === "s" && question === "end") reply("same");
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

  return (
    <main className={styles.page}>
      <header className={styles.top}>
        <Link className={styles.home} href="/"><Icon name="chart" />GraphVoice</Link>
        <h1>用手找出兩條線相交的地方</h1>
      </header>

      <section className={styles.stage} aria-label="練習">
        {doubt ? <DoubtView doubt={doubt} onClose={() => showDoubt(null)} />
          : <Board handle={board} lesson={lesson} covered={hidden} pins={pins}
            active={practicing && source === "pointer"} onPoint={point => { at.current = point; }} />}
        <p id="touch-keys" className="visually-hidden">方向鍵移動，按住 Shift 移動較快，Enter 確認位置，R 重聽上一句。回答小題時按 A、B，一樣高按 S。</p>
        <p className={styles.caption} aria-live={silent ? "assertive" : "off"} data-empty={!caption || undefined}>
          {caption || "按「開始練習」，用聲音帶你找，不會先說答案。"}
        </p>
        {silent && practicing && <p className={styles.note}>這台裝置沒有繁體中文語音，提示改用文字顯示。</p>}

        <div className={styles.controls}>
          {question ? <Fragment key="question">
            <button type="button" className={styles.primary} onClick={() => reply("a")}>{question === "end" ? `${lesson.lines[0].name}比較高` : lesson.lines[0].name}</button>
            <button type="button" className={styles.primary} onClick={() => reply("b")}>{question === "end" ? `${lesson.lines[1].name}比較高` : lesson.lines[1].name}</button>
            {question === "end" && <button type="button" onClick={() => reply("same")}>一樣高</button>}
          </Fragment> : practicing ? <Fragment key="practice">
            <button type="button" className={styles.primary} onClick={confirm}><Icon name="check" />我找到了</button>
            <button type="button" onClick={() => speak(caption)}><Icon name="play" />重聽</button>
            <button type="button" onClick={stop}><Icon name="stop" />停止</button>
          </Fragment> : <Fragment key="start">
            <button ref={next} type="button" className={styles.primary} onClick={() => start(phase === "done" ? (index + 1) % lessons.length : index)}>
              <Icon name={phase === "done" ? "right" : "play"} />{phase === "done" ? "下一題" : "開始練習"}
            </button>
            {phase === "done" && <button type="button" onClick={() => start()}>同一題再走一次</button>}
          </Fragment>}
        </div>

        <fieldset className={styles.options} disabled={practicing}>
          <legend className="visually-hidden">練習設定</legend>
          <label>題目
            <select value={index} onChange={event => choose(Number(event.target.value))}>
              {lessons.map((item, key) => <option key={key} value={key}>{key === LESSONS.length ? "老師出的題" : item.title}</option>)}
            </select>
          </label>
          <label>手指位置
            <select value={source} onChange={event => setSource(event.target.value as "pointer" | "camera")}>
              <option value="pointer">觸控或滑鼠</option>
              <option value="camera">鏡頭看手指</option>
            </select>
          </label>
          <label className={styles.check}>
            <input type="checkbox" checked={covered} onChange={event => setCovered(event.target.checked)} />
            蓋住圖，只靠聲音和觸覺
          </label>
          {sheet && <a href={sheet} target="_blank" rel="noreferrer">列印凸線圖</a>}
          {memory && <button type="button" onClick={forget}>換一位學生</button>}
        </fieldset>
        <Intake axes={lesson} disabled={practicing} onMade={accept} onDoubt={showDoubt} />
      </section>

      <aside className={styles.teacher} aria-label="老師看的">
        <div className={styles.camera} hidden={!practicing || source !== "camera"}>
          <div className={styles.view}>
            <video ref={video} muted playsInline aria-label="鏡頭畫面" />
            <span ref={tip} className={styles.tip} hidden />
          </div>
          <p>{TRACKER_TEXT[tracker]}</p>
        </div>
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
