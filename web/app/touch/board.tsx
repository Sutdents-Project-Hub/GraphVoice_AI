"use client";

import { useImperativeHandle, useRef, type KeyboardEvent, type PointerEvent, type Ref } from "react";
import { SHEET, toSheet, type Lesson, type SheetPoint } from "@/lib/lesson";
import styles from "./touch.module.css";

export type Pin = SheetPoint & { id: number };
export type BoardHandle = {
  move(at: SheetPoint | null): void;
  clear(): void;
  focus(): void;
};

const { plot } = SHEET;
const STEP_MM = 2;
const TRAIL_POINTS = 1500;

function ticks({ min, max, tick }: { min: number; max: number; tick: number }) {
  return Array.from({ length: Math.round((max - min) / tick) + 1 }, (_, index) => min + index * tick);
}

export function Board({ lesson, covered, pins, active, onPoint, handle }: {
  lesson: Lesson;
  covered: boolean;
  pins: Pin[];
  /** True while this drawing itself is the touch surface. */
  active: boolean;
  onPoint: (at: SheetPoint) => void;
  handle: Ref<BoardHandle>;
}) {
  const svg = useRef<SVGSVGElement>(null);
  const finger = useRef<SVGGElement>(null);
  const trail = useRef<SVGPathElement>(null);
  const path = useRef<string[]>([]);
  const lifted = useRef(true);
  const pointer = useRef<number | null>(null);
  const keyboard = useRef<SheetPoint>({ x: plot.left, y: plot.top + plot.height / 2 });

  useImperativeHandle(handle, () => ({
    move(at) {
      finger.current?.toggleAttribute("data-on", Boolean(at));
      if (!at) {
        lifted.current = true;
        return;
      }
      finger.current?.setAttribute("transform", `translate(${at.x.toFixed(1)} ${at.y.toFixed(1)})`);
      const next = `${lifted.current ? "M" : "L"}${at.x.toFixed(1)} ${at.y.toFixed(1)}`;
      if (path.current.at(-1)?.slice(1) === next.slice(1)) return;
      path.current.push(next);
      lifted.current = false;
      if (path.current.length > TRAIL_POINTS) {
        path.current.shift();
        path.current[0] = `M${path.current[0].slice(1)}`;
      }
      trail.current?.setAttribute("d", path.current.join(""));
    },
    clear() {
      path.current = [];
      lifted.current = true;
      keyboard.current = { x: plot.left, y: plot.top + plot.height / 2 };
      trail.current?.setAttribute("d", "");
      finger.current?.removeAttribute("data-on");
    },
    focus: () => svg.current?.focus({ preventScroll: true }),
  }), []);

  function locate(event: PointerEvent): SheetPoint {
    // The matrix also covers the blank margins when the box is wider than the sheet.
    const { x, y } = new DOMPoint(event.clientX, event.clientY).matrixTransform(svg.current!.getScreenCTM()!.inverse());
    return { x: Math.max(0, Math.min(SHEET.width, x)), y: Math.max(0, Math.min(SHEET.height, y)) };
  }
  function track(event: PointerEvent) {
    // Touching means pressed: a hovering mouse must not drag the finger away on its way to a button.
    if (!active || !event.buttons || (pointer.current !== null && pointer.current !== event.pointerId)) return;
    if (pointer.current === null) svg.current?.setPointerCapture(event.pointerId);
    pointer.current = event.pointerId;
    keyboard.current = locate(event);
    onPoint(keyboard.current);
  }
  function release(event: PointerEvent) {
    if (pointer.current !== event.pointerId) return;
    // The last spot stays put, so the same hand can lift and press the confirm button.
    pointer.current = null;
    lifted.current = true;
  }
  function step(event: KeyboardEvent) {
    const move = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }[event.key];
    if (!active || !move) return;
    event.preventDefault();
    const size = event.shiftKey ? STEP_MM * 5 : STEP_MM;
    keyboard.current = {
      x: Math.max(plot.left, Math.min(plot.left + plot.width, keyboard.current.x + move[0] * size)),
      y: Math.max(plot.top, Math.min(plot.top + plot.height, keyboard.current.y + move[1] * size)),
    };
    onPoint(keyboard.current);
  }

  return (
    <svg ref={svg} className={styles.board} viewBox={`0 0 ${SHEET.width} ${SHEET.height}`}
      data-active={active || undefined} data-covered={covered || undefined}
      role="application" tabIndex={active ? 0 : -1}
      aria-label={covered ? "圖板已蓋住。用手指、滑鼠或方向鍵移動。" : `圖板：${lesson.title}。用手指、滑鼠或方向鍵移動。`}
      aria-describedby="touch-keys"
      onPointerDown={track} onPointerMove={track} onPointerUp={release}
      onPointerCancel={release} onKeyDown={step}>
      <rect className={styles.sheet} width={SHEET.width} height={SHEET.height} rx="5" />
      <g className={styles.graph}>
        {ticks(lesson.x).map(value => {
          const { x } = toSheet(lesson, value, lesson.y.min);
          return <g key={`x${value}`}>
            <path className={value === 0 ? styles.axis : styles.grid} d={`M${x} ${plot.top}v${plot.height}`} />
            <text className={styles.tick} x={x} y={plot.top + plot.height + 9} textAnchor="middle">{value}</text>
          </g>;
        })}
        {ticks(lesson.y).map(value => {
          const { y } = toSheet(lesson, lesson.x.min, value);
          return <g key={`y${value}`}>
            <path className={value === 0 ? styles.axis : styles.grid} d={`M${plot.left} ${y}h${plot.width}`} />
            <text className={styles.tick} x={plot.left - 5} y={y + 2} textAnchor="end">{value}</text>
          </g>;
        })}
        {lesson.lines.map(line => {
          const from = toSheet(lesson, line.from, line.m * line.from + line.b);
          const to = toSheet(lesson, line.to, line.m * line.to + line.b);
          const d = `M${from.x} ${from.y}L${to.x} ${to.y}`;
          return <g key={line.id} data-line={line.id}>
            <path className={styles.cast} d={d} />
            <path className={styles.ridge} d={d} />
            <path className={styles.shine} d={d} />
            <text className={styles.name} x={to.x + 5} y={to.y + 2}>{line.name.replace("線 ", "")}</text>
          </g>;
        })}
      </g>
      <path ref={trail} className={styles.trail} />
      {pins.map(pin => <circle key={pin.id} className={styles.pin} cx={pin.x} cy={pin.y} r="3" />)}
      <g ref={finger} className={styles.finger}>
        <circle r="7" />
        <circle r="2" />
      </g>
    </svg>
  );
}
