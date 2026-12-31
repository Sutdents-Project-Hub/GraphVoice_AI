"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError, readTouchBoard, readTouchImage, type TouchProblem } from "@/lib/api";
import type { Lesson } from "@/lib/lesson";
import { LESSONS } from "./lessons";
import styles from "./touch.module.css";

export type Made = { lesson: Lesson; sheet: string | null; note: string };
export type Doubt = { url: string; problems: TouchProblem[] };

// The numbers printed on /sheets/board.svg, which has the same axes as the first lesson.
const BOARD_AXES = { x: LESSONS[0].x, y: LESSONS[0].y };

/** Teachers bring their own question: a printed graph, or two ropes on the marked board. */
export function Intake({ disabled, busy, onBusy, onMade, onDoubt }: {
  disabled: boolean;
  /** A picture is being read. Shared, so that practice cannot start on the question it will replace. */
  busy: boolean;
  onBusy: (busy: boolean) => void;
  onMade: (made: Made) => void;
  onDoubt: (doubt: Doubt | null) => void;
}) {
  const [error, setError] = useState("");
  const work = useRef<AbortController | null>(null);
  useEffect(() => () => {
    work.current?.abort();
    onBusy(false);
  }, [onBusy]);

  async function take(input: HTMLInputElement, kind: "graph" | "ropes") {
    const file = input.files?.[0];
    input.value = "";
    if (!file) return;
    work.current?.abort();
    const { signal } = work.current = new AbortController();
    onBusy(true);
    setError("");
    onDoubt(null);
    try {
      if (kind === "ropes") {
        const { lesson, spoken_summary } = await readTouchBoard(file, BOARD_AXES, signal);
        if (!signal.aborted) onMade({ lesson, sheet: null, note: spoken_summary });
      } else {
        const { reading, image } = await readTouchImage(file, signal);
        if (signal.aborted) return;
        if (reading.status === "ready" && reading.lesson) {
          onMade({
            lesson: reading.lesson, note: "圖已核對，可以開始練習。",
            sheet: reading.sheet_svg ? URL.createObjectURL(new Blob([reading.sheet_svg], { type: "image/svg+xml" })) : null,
          });
        } else onDoubt({ url: URL.createObjectURL(image), problems: reading.problems });
      }
    } catch (reason) {
      if (signal.aborted) return;
      setError(reason instanceof ApiError ? reason.message : "連不上讀圖服務，請確認後端已啟動。");
    } finally {
      if (!signal.aborted) onBusy(false);
    }
  }

  function cancel() {
    work.current?.abort();
    onBusy(false);
  }

  return (
    <div className={styles.intake}>
      <span>自己出題</span>
      <label className={styles.file} data-disabled={disabled || busy || undefined}>
        <input type="file" accept="image/png,image/jpeg" disabled={disabled || busy} onChange={event => void take(event.target, "graph")} />
        上傳函數圖
      </label>
      <label className={styles.file} data-disabled={disabled || busy || undefined}>
        <input type="file" accept="image/png,image/jpeg" capture="environment" disabled={disabled || busy} onChange={event => void take(event.target, "ropes")} />
        拍繩子圖板
      </label>
      <a href="/sheets/board.svg" target="_blank" rel="noreferrer">列印空白圖板</a>
      <span role="status">{busy ? "正在讀圖，請稍等。" : error}</span>
      {busy && <button type="button" onClick={cancel}>取消讀圖</button>}
    </div>
  );
}

/** The picture was not certain enough to teach from, so show the teacher where to look. */
export function DoubtView({ doubt, onClose }: { doubt: Doubt; onClose: () => void }) {
  const [size, setSize] = useState({ width: 1, height: 1 });
  return (
    <section className={styles.doubt} aria-labelledby="doubt-title">
      <div className={styles.photo}>
        {/* eslint-disable-next-line @next/next/no-img-element -- a local blob, nothing to optimise */}
        <img src={doubt.url} alt="剛上傳的圖" onLoad={event => setSize({ width: event.currentTarget.naturalWidth, height: event.currentTarget.naturalHeight })} />
        {doubt.problems.map(({ box }, index) => box && (
          <span key={index} aria-hidden="true" style={{
            left: `${box.left / size.width * 100}%`, top: `${box.top / size.height * 100}%`,
            width: `${(box.right - box.left) / size.width * 100}%`, height: `${(box.bottom - box.top) / size.height * 100}%`,
          }}><b>{index + 1}</b></span>
        ))}
      </div>
      <div>
        <div role="alert">
          <h2 id="doubt-title">這張圖還不能出題</h2>
          <p>有地方核對不起來，先請老師看過，不會拿來教學生。</p>
          <ol>{doubt.problems.map((problem, index) => <li key={index}>{problem.message}</li>)}</ol>
        </div>
        <button type="button" onClick={onClose}>回到練習</button>
      </div>
    </section>
  );
}
