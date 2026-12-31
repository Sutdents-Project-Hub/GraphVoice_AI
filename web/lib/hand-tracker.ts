import { SHEET, type FingerReading, type SheetPoint } from "./lesson";
import { detectMarkers } from "./markers";
import { distance, smooth, timeout, updatePlane, type Filter, type Sheet } from "./touch-geometry";

export type TrackerStatus =
  | "loading"
  | "need_markers"
  | "place_finger"
  | "tracking"
  | "finger_lost"
  | "moved"
  | "slow"
  | "error";
export type TrackerFrame = {
  /** Fingertip in video pixels. */
  tip: SheetPoint | null;
  /** The same reading the coach gets, in sheet millimetres. */
  at: SheetPoint | null;
  markers: number[];
  toImage: ((p: SheetPoint) => SheetPoint) | null;
};
type Options = {
  video: HTMLVideoElement;
  onReading(r: FingerReading): void;
  onStatus(s: TrackerStatus): void;
  onFrame?(f: TrackerFrame): void;
};

type Hand = { tip: SheetPoint; palm: SheetPoint };
type Selection = {
  hand: Hand;
  since: number;
  seen: number;
  locked: boolean;
  /** Fingertips seen while resting on the start ring. */
  rest: SheetPoint[];
  /** Detected tip minus the spot that really touches the sheet; fixed when the finger locks. */
  bias: SheetPoint;
  /** A hand that appeared after a gap and still has to prove it is the same one. */
  back: { hand: Hand; since: number } | null;
  /** Frames since then in which this hand was not found. */
  missed: number;
};

// The raised ring printed at START in backend/app/tactile.py.
export const start: SheetPoint = { x: 28, y: 184 };

function offset(rest: SheetPoint[]): SheetPoint {
  const middle = (axis: "x" | "y") => rest.map((p) => p[axis]).sort((a, b) => a - b)[rest.length >> 1];
  const x = middle("x") - start.x,
    y = middle("y") - start.y;
  const shrink = Math.min(1, 15 / Math.max(1, Math.hypot(x, y)));
  return { x: x * shrink, y: y * shrink };
}

// How long a locked finger may vanish and still resume near where it was. A busy computer can
// stall for half a second, which must not send the learner back to the start.
export const hold = 6000;
/** Longest gap between two frames that still counts as one unbroken look, for slow computers. */
const slow = 1000;
/** After a gap, a hand must stay this long before its position is used again. */
export const settle = 300;
/** Without markers on both sides for this long, nothing shows that the sheet has not been moved. */
export const blind = 2000;
/** A visible page that gets no new frame for this long has a frozen camera. */
const frozen = 4000;
/** Average time per frame beyond which the coach cannot count on three readings within 800 ms. */
const crawl = 350;

// The same hand comes back pointing much the same way and just as large. A helper reaching in
// from the side does not.
function alike(a: Hand, b: Hand): boolean {
  const way = (h: Hand) => ({ x: h.tip.x - h.palm.x, y: h.tip.y - h.palm.y });
  const [p, q] = [way(a), way(b)];
  const sizes = Math.hypot(p.x, p.y) * Math.hypot(q.x, q.y);
  const ratio = Math.hypot(p.x, p.y) / Math.max(1, Math.hypot(q.x, q.y));
  return sizes > 0 && (p.x * q.x + p.y * q.y) / sizes >= Math.cos(Math.PI / 4) && ratio > 0.6 && ratio < 1.6;
}

// Both points are in mm. Do not transfer a lock to a distant or ambiguous second hand.
export function selectHand(previous: Selection | null, hands: Hand[], t: number): Selection | null {
  const nearStart = (h: Hand) => distance(h.tip, start) <= 20;
  if (previous && t - previous.seen <= (previous.locked ? hold : slow)) {
    const within = (from: Hand, limit: number) =>
      hands.filter((h) => distance(h.tip, from.tip) <= limit && distance(h.palm, from.palm) <= limit);
    // A slow computer also leaves long gaps, but then no frame in between lacked the hand.
    // Then only a short way: a larger jump could be another hand.
    const gap = t - previous.seen;
    if (gap > slow || (gap > timeout && (previous.missed || within(previous.hand, 20).length !== 1))) {
      // After a real gap the learner may have moved on, so a hand that is alone gets more room.
      // Checked afresh in every frame, so the learner's own hand wins as soon as it is back.
      const found = within(previous.hand, hands.length === 1 ? 90 : 35);
      if (found.length !== 1 || !alike(found[0], previous.hand)) return { ...previous, back: null, missed: previous.missed + 1 };
      const same = previous.back && distance(found[0].tip, previous.back.hand.tip) <= 35;
      const since = same ? previous.back!.since : t;
      if (t - since < settle) return { ...previous, back: { hand: found[0], since } };
      return { ...previous, hand: found[0], seen: t, back: null, missed: 0 };
    }
    const nearby = within(previous.hand, Math.min(35, 9 + (t - previous.seen) * 0.35))
      .filter((h) => t - previous.seen <= timeout || alike(h, previous.hand));
    if (nearby.length !== 1) return previous.locked ? { ...previous, missed: previous.missed + 1 } : null;
    const hand = nearby[0];
    if (!previous.locked && !nearStart(hand)) return null;
    if (previous.locked) return { ...previous, hand, seen: t, back: null, missed: 0 };
    const rest = [...previous.rest, hand.tip];
    const locked = t - previous.since >= 1000;
    return { hand, since: previous.since, seen: t, locked, rest, bias: locked ? offset(rest) : previous.bias, back: null, missed: 0 };
  }
  const candidates = hands.filter(nearStart);
  if (candidates.length !== 1) return null;
  const [hand] = candidates;
  return { hand, since: t, seen: t, locked: false, rest: [hand.tip], bias: { x: 0, y: 0 }, back: null, missed: 0 };
}

/** Smooths and brightens a dark frame. In dim rooms it is mostly the grain that hides the hand. */
export function brighten({ data, width }: Pick<ImageData, "data" | "width">): Uint8ClampedArray<ArrayBuffer> | null {
  const greens: number[] = [];
  for (let i = 1; i < data.length; i += 4 * 97) greens.push(data[i]);
  // The paper is the brightest large thing in view.
  const paper = greens.sort((a, b) => a - b)[Math.floor(greens.length * 0.95)];
  const gain = Math.min(3.5, 210 / Math.max(1, paper));
  if (gain < 1.3) return null;
  const out = new Uint8ClampedArray(data.length).fill(255);
  const row = 4 * width;
  for (let i = row + 4; i < data.length - row - 4; i++) {
    if (i % 4 === 3) continue;
    const near = data[i - 4] + data[i + 4] + data[i - row] + data[i + row];
    const corner = data[i - row - 4] + data[i - row + 4] + data[i + row - 4] + data[i + row + 4];
    out[i] = ((4 * data[i] + 2 * near + corner) / 16) * gain;
  }
  return out;
}

async function loadModel() {
  const { FilesetResolver, HandLandmarker } = await import("@mediapipe/tasks-vision");
  const files = await FilesetResolver.forVisionTasks("/mediapipe");
  return HandLandmarker.createFromOptions(files, {
    baseOptions: { modelAssetPath: "/mediapipe/hand_landmarker.task" },
    runningMode: "VIDEO",
    numHands: 2,
  });
}

export async function createHandTracker(o: Options) {
  const { video } = o;
  o.onStatus("loading");
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  if (!ctx) {
    o.onStatus("error");
    throw new Error("無法建立影像畫布");
  }
  const context = ctx;
  const model = await loadModel().catch((error) => {
    o.onStatus("error");
    throw error;
  });
  let plane: Sheet | null = null,
    selection: Selection | null = null,
    filter: Filter | null = null;
  let running = false,
    disposed = false,
    moved = false;
  // When a marker last confirmed the plane, and the frame size the plane belongs to.
  let checked = 0,
    size = "";
  // Running average of the time between frames.
  let pace = 0,
    last = 0;
  let request = 0,
    watchdog = 0,
    alarm = 0;
  let status: TrackerStatus = "loading";
  function report(next: TrackerStatus) {
    if (status !== next) {
      status = next;
      o.onStatus(next);
    }
  }
  function reset() {
    plane = selection = filter = null;
    moved = false;
    window.clearTimeout(watchdog);
  }
  function stop() {
    running = false;
    window.clearTimeout(alarm);
    video.cancelVideoFrameCallback(request);
    reset();
  }
  function expire() {
    if (!running || !filter) return;
    filter = null;
    o.onReading({ t: performance.now(), at: null });
    report("finger_lost");
    o.onFrame?.({ tip: null, at: null, markers: [], toImage: plane?.toImage ?? null });
  }
  // Browsers also pause frames for a hidden tab, which is no fault of the camera.
  function guard() {
    window.clearTimeout(alarm);
    alarm = window.setTimeout(() => {
      if (document.hidden) return guard();
      stop();
      report("error");
    }, frozen);
  }
  function tick() {
    if (!running) return;
    request = video.requestVideoFrameCallback(tick);
    guard();
    const t = performance.now();
    pace += (Math.min(1000, last ? t - last : 0) - pace) / 10;
    last = t;
    if (pace > crawl) {
      stop();
      report("slow");
      return;
    }
    try {
      const w = video.videoWidth,
        h = video.videoHeight;
      const scale = Math.min(1, 960 / Math.max(w, h));
      const width = Math.round(w * scale),
        height = Math.round(h * scale);
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      context.drawImage(video, 0, 0, width, height);
      const frame = context.getImageData(0, 0, width, height);
      const markers = detectMarkers(frame);
      for (const marker of markers) {
        for (const p of marker.corners) {
          p.x *= w / width;
          p.y *= h / height;
        }
      }
      if (plane && size !== `${w}x${h}`) {
        plane = null;
        moved = true;
      }
      size = `${w}x${h}`;
      if (!moved) {
        const next = updatePlane(plane, markers);
        ({ plane, moved } = next);
        if (next.sure) checked = t;
      }
      let tip: SheetPoint | null = null;
      const trusted = plane !== null && t - checked <= blind;
      if (!plane || !trusted) {
        // The plane is kept while the markers are only covered, so practice can resume in place.
        if (!plane) selection = null;
        filter = null;
        report(moved ? "moved" : "need_markers");
      } else {
        const { toSheet, toImage } = plane;
        const bright = brighten(frame);
        const { landmarks } = model.detectForVideo(bright ? new ImageData(bright, width, height) : video, t);
        const hands = landmarks.map((points) => {
          const point = (i: number) => toSheet({ x: points[i].x * w, y: points[i].y * h });
          return { tip: point(8), palm: point(9) };
        });
        const visible = hands.filter(({ tip: p }) =>
          p.x >= 0 && p.x <= SHEET.width && p.y >= 0 && p.y <= SHEET.height
        );
        selection = selectHand(selection, visible, t);
        const touch = selection?.seen === t
          ? { x: selection.hand.tip.x - selection.bias.x, y: selection.hand.tip.y - selection.bias.y }
          : null;
        if (touch) tip = toImage(touch);
        const raw = selection?.locked ? touch : null;
        filter = smooth(filter, raw, t).filter;
        report(filter ? "tracking" : selection?.locked ? "finger_lost" : "place_finger");
        window.clearTimeout(watchdog);
        if (filter) {
          const remaining = filter.t + timeout - performance.now();
          watchdog = window.setTimeout(expire, Math.max(0, remaining));
        }
      }
      o.onReading({ t, at: filter?.at ?? null, held: filter !== null && filter.t !== t });
      o.onFrame?.({ tip, at: filter?.at ?? null, markers: markers.map((m) => m.id), toImage: trusted ? plane!.toImage : null });
    } catch {
      stop();
      report("error");
      o.onReading({ t, at: null });
    }
  }
  return {
    start() {
      if (running || disposed) return;
      running = true;
      pace = last = 0;
      report("need_markers");
      guard();
      request = video.requestVideoFrameCallback(tick);
    },
    stop,
    relock() {
      reset();
      if (running) {
        report("need_markers");
        o.onReading({ t: performance.now(), at: null });
      }
    },
    dispose() {
      if (disposed) return;
      stop();
      disposed = true;
      canvas.width = canvas.height = 0;
      model.close();
    },
  };
}
