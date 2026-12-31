"use client";

import { useImperativeHandle, useRef, type Ref } from "react";
import { SHEET, toSheet, type Lesson, type SheetPoint } from "@/lib/lesson";
import type { TrackerFrame } from "./engine";
import styles from "./touch.module.css";

export type LiveHandle = { draw(frame: TrackerFrame): void; clear(): void };

const TRAIL_POINTS = 900;

/** The camera picture, with what the program knows about it drawn on top. */
export function Live({ lesson, covered, active, video, handle }: {
  lesson: Lesson;
  covered: boolean;
  active: boolean;
  video: Ref<HTMLVideoElement>;
  handle: Ref<LiveHandle>;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const lines = useRef<(SVGPathElement | null)[]>([]);
  const squares = useRef<SVGPathElement>(null);
  const trail = useRef<SVGPathElement>(null);
  const tip = useRef<SVGGElement>(null);
  // In sheet millimetres, so the trail stays on the paper when the alignment improves.
  const walked = useRef<(SheetPoint | null)[]>([]);

  useImperativeHandle(handle, () => ({
    draw({ tip: finger, at, markers, toImage }) {
      const { videoWidth, videoHeight } = svg.current!.previousElementSibling as HTMLVideoElement;
      if (!videoWidth) return;
      svg.current!.setAttribute("viewBox", `0 0 ${videoWidth} ${videoHeight}`);
      svg.current!.toggleAttribute("data-aligned", Boolean(toImage));
      const place = (point: SheetPoint) => {
        const { x, y } = toImage!(point);
        return `${x.toFixed(1)} ${y.toFixed(1)}`;
      };
      if (at || walked.current.at(-1)) walked.current.push(at);
      if (walked.current.length > TRAIL_POINTS) walked.current.shift();
      if (toImage) {
        lesson.lines.forEach(({ m, b, from, to }, index) => lines.current[index]?.setAttribute("d",
          `M${place(toSheet(lesson, from, m * from + b))}L${place(toSheet(lesson, to, m * to + b))}`));
        const r = SHEET.marker.size / 2;
        squares.current?.setAttribute("d", markers.map(id => {
          const [x, y] = SHEET.marker.at[id];
          return `M${[[-r, -r], [r, -r], [r, r], [-r, r]].map(([dx, dy]) => place({ x: x + dx, y: y + dy })).join("L")}Z`;
        }).join(""));
        trail.current?.setAttribute("d", walked.current.map((point, index, all) =>
          point ? `${all[index - 1] ? "L" : "M"}${place(point)}` : "").join(""));
      }
      tip.current?.toggleAttribute("data-on", Boolean(finger));
      if (finger) tip.current?.setAttribute("transform", `translate(${finger.x.toFixed(1)} ${finger.y.toFixed(1)})`);
    },
    clear() {
      walked.current = [];
      svg.current?.removeAttribute("data-aligned");
      for (const path of [...lines.current, squares.current, trail.current]) path?.setAttribute("d", "");
      tip.current?.removeAttribute("data-on");
    },
  }), [lesson]);

  return (
    <div className={styles.live} hidden={!active} data-covered={covered || undefined}>
      <video ref={video} muted playsInline aria-label="鏡頭畫面" />
      <svg ref={svg} aria-hidden="true">
        <path ref={squares} className={styles.squares} />
        {lesson.lines.map((line, index) => (
          <path key={line.id} ref={item => { lines.current[index] = item; }} className={styles.guide} data-line={line.id} />
        ))}
        <path ref={trail} className={styles.walked} />
        <g ref={tip} className={styles.tip}><circle r="17" /><circle r="5" /></g>
      </svg>
    </div>
  );
}
