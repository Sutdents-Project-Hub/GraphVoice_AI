import { useEffect, useImperativeHandle, useRef, useState, type Ref } from "react";
import { redirectIfLocked } from "./session-error";
import { readTrace, type TracePoint } from "@/lib/api";
import { formatQuestionNumber } from "@/lib/workbench";
import { Icon } from "./icons";

type TraceProps = {
  sceneId: string;
  lines: string[];
  bounds: number[];
  blocked: boolean;
  controls: Ref<{ stop: () => void }>;
  onListen: () => void;
  onPosition: (point: TracePoint) => void;
};

// A shared pitch scale makes higher and lower comparable even on a mono speaker.
// Separate attacks let the listener follow each line through a crossing.
function soundPair(context: AudioContext, point: TracePoint, [low, high]: number[]) {
  if (!(high > low) || !point.comparison?.higher || point.status !== "answered") return [];
  return point.comparison.series.map(({ value }, index) => {
    const tone = context.createOscillator();
    const envelope = context.createGain();
    const start = context.currentTime + index * 0.21;
    tone.type = index === 0 ? "sine" : "triangle";
    tone.frequency.value = 260 * Math.pow(2, (value - low) / (high - low) * 1.5);
    envelope.gain.setValueAtTime(0, start);
    envelope.gain.linearRampToValueAtTime(0.075, start + 0.018);
    envelope.gain.linearRampToValueAtTime(0, start + 0.18);
    tone.connect(envelope).connect(context.destination);
    tone.start(start);
    tone.stop(start + 0.19);
    return tone;
  });
}

export function Trace({ sceneId, lines, bounds, controls, onListen, onPosition, blocked }: TraceProps) {
  const [points, setPoints] = useState<TracePoint[]>();
  const [index, setIndex] = useState(0);
  const [auto, setAuto] = useState(false);
  const [sound, setSound] = useState(false);
  const [message, setMessage] = useState("");
  const [attempt, setAttempt] = useState(0);
  const timer = useRef<number | undefined>(undefined);
  const audio = useRef<AudioContext | undefined>(undefined);
  const tones = useRef<OscillatorNode[]>([]);
  const generation = useRef(0);

  useEffect(() => {
    const controller = new AbortController();
    readTrace(sceneId, controller.signal).then(rows => {
      if (!controller.signal.aborted) setPoints(rows);
    }).catch(reason => {
      if (redirectIfLocked(reason)) return;
      if (!controller.signal.aborted) setMessage("無法讀取探索位置，仍可用文字提問。");
    });
    return () => controller.abort();
  }, [sceneId, attempt]);

  function stop() {
    generation.current++;
    window.clearTimeout(timer.current);
    tones.current.forEach(tone => { tone.stop(); tone.disconnect(); });
    tones.current = [];
    setAuto(false);
  }

  useImperativeHandle(controls, () => ({ stop }));
  useEffect(() => {
    const pause = () => { if (document.hidden) stop(); };
    const escape = (event: KeyboardEvent) => { if (event.key === "Escape") stop(); };
    document.addEventListener("visibilitychange", pause);
    document.addEventListener("keydown", escape);
    return () => {
      document.removeEventListener("visibilitychange", pause);
      document.removeEventListener("keydown", escape);
      stop();
      void audio.current?.close();
      audio.current = undefined;
    };
  }, []);

  function enableAudio() {
    try {
      const context = audio.current ??= new AudioContext();
      const run = generation.current;
      void context.resume().catch(() => {
        if (run === generation.current) unavailable();
      });
      return context;
    } catch {
      unavailable();
    }
  }

  function unavailable() {
    stop();
    setSound(false);
    setMessage("裝置無法播放音調，請用方向鍵讀取文字。");
  }

  function move(next: number, scan = false) {
    if (!points?.[next] || blocked) return;
    onListen();
    stop();
    setMessage("");
    const context = scan || sound ? enableAudio() : undefined;
    const run = generation.current;
    const advance = (position: number) => {
      if (run !== generation.current) return;
      const point = points[position];
      setIndex(position);
      onPosition(point);
      if (context) tones.current = soundPair(context, point, bounds);
      if (context && scan) {
        setAuto(true);
        timer.current = window.setTimeout(() => {
          if (position + 1 < points.length) advance(position + 1);
          else if (run === generation.current) setAuto(false);
        }, 550);
      }
    };
    advance(next);
  }

  const heading = <h2 id="exploration-title" tabIndex={-1}>聽圖 · 沿 x 軸比較兩條線</h2>;
  if (!points?.length) return <section className="exploration-panel" aria-labelledby="exploration-title">
    <div className="subsection-heading">{heading}</div>
    <p role="status">{message || (points ? "兩條線缺少可共同探索的區間。" : "正在核對兩條線的可見位置…")}</p>
    {message && <button className="text-button" onClick={() => { document.getElementById("exploration-title")?.focus(); setMessage(""); setAttempt(attempt + 1); }}>重新讀取</button>}
  </section>;
  const point = points[index];
  const last = points.length - 1;
  const muted = points.filter(row => !row.comparison?.higher || row.status !== "answered").length;
  return <section className="exploration-panel" aria-labelledby="exploration-title">
    <div className="subsection-heading">
      {heading}
      <button type="button" className="quiet-button" disabled={blocked || muted === points.length}
        onClick={() => auto ? stop() : move(0, true)}>
        <Icon name={auto ? "stop" : "play"} />{auto ? "停止播放走勢" : "聽兩線走勢"}
      </button>
    </div>
    <p id="trace-help" className="microcopy">由左往右，先聽 {lines[0]}，再聽 {lines[1]}。音越高，y 越大。按方向鍵逐點讀取，Esc 停止。{muted > 0 && `有 ${muted} 處無法判定高低，會留白。`}</p>
    <div className="exploration-controls">
      <button type="button" className="quiet-button" aria-label="向左移動一個 x 步驟" disabled={blocked || index === 0} onClick={() => move(index - 1)}><Icon name="minus" /></button>
      <label className="exploration-range" htmlFor="exploration-step">x 位置約為 {formatQuestionNumber(point.x)}
        <input id="exploration-step" aria-label="沿 x 軸探索位置" aria-describedby="trace-help" type="range" min={0} max={last}
          disabled={blocked} step={1} value={index} aria-valuetext={`x 約為 ${formatQuestionNumber(point.x)}`} onChange={event => move(Number(event.target.value))} />
      </label>
      <button type="button" className="quiet-button" aria-label="向右移動一個 x 步驟" disabled={blocked || index === last} onClick={() => move(index + 1)}><Icon name="plus" /></button>
    </div>
    <p className="exploration-readout" aria-live={auto ? "off" : "polite"} aria-atomic="true">{point.display_text}</p>
    <div className="exploration-options">
      <label><input type="checkbox" checked={sound} disabled={blocked} onChange={event => {
        stop();
        const checked = event.target.checked;
        if (checked) { onListen(); setMessage(""); }
        setSound(checked && Boolean(enableAudio()));
      }} />啟用雙音提示（預設關閉）</label>
      {sound && <button type="button" className="text-button" onClick={() => { stop(); setSound(false); }}>停止音調提示並關閉</button>}
    </div>
    {message && <p role="status">{message}</p>}
    <details className="trace-table">
      <summary>查看共同可見段的 {points.length} 個取樣位置</summary>
      <p className="microcopy">只取最長的共同可見段內側。兩線接近時，請用交點問題另行驗算。</p>
      <ol>{points.map((row, i) => <li key={row.x} aria-current={i === index ? "step" : undefined}>{row.display_text}</li>)}</ol>
    </details>
  </section>;
}
