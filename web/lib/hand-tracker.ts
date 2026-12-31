import { SHEET, type FingerReading, type SheetPoint } from "./lesson";
import { detectMarkers } from "./markers";
import { distance, smooth, timeout, updatePlane, type Filter, type Plane } from "./touch-geometry";

export type TrackerStatus =
  | "loading"
  | "need_markers"
  | "place_finger"
  | "tracking"
  | "finger_lost"
  | "moved"
  | "error";
export type TrackerFrame = {
  tip: SheetPoint | null;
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
type Selection = { hand: Hand; since: number; seen: number; locked: boolean };

// How long a locked finger may vanish and still resume near where it was. A busy computer can
// stall for half a second, which must not send the learner back to the start.
export const hold = 6000;

// Both points are in mm. Do not transfer a lock to a distant or ambiguous second hand.
export function selectHand(previous: Selection | null, hands: Hand[], t: number): Selection | null {
  const { left, top, height } = SHEET.plot;
  const nearStart = (h: Hand) => distance(h.tip, { x: left, y: top + height }) <= 25;
  if (previous && t - previous.seen <= (previous.locked ? hold : timeout)) {
    // After a real gap the first fit may be off, so a hand that is alone gets more room.
    const alone = hands.length === 1 && t - previous.seen > timeout;
    const limit = alone ? 90 : Math.min(35, 9 + (t - previous.seen) * 0.35);
    const nearby = hands.filter(
      (h) =>
        distance(h.tip, previous.hand.tip) <= limit && distance(h.palm, previous.hand.palm) <= limit,
    );
    if (nearby.length !== 1) return previous.locked ? previous : null;
    const hand = nearby[0];
    if (!previous.locked && !nearStart(hand)) return null;
    return {
      hand,
      since: previous.since,
      seen: t,
      locked: previous.locked || t - previous.since >= 1000,
    };
  }
  const candidates = hands.filter(nearStart);
  return candidates.length === 1 ? { hand: candidates[0], since: t, seen: t, locked: false } : null;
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
  let plane: Plane | null = null,
    selection: Selection | null = null,
    filter: Filter | null = null;
  let running = false,
    disposed = false,
    moved = false;
  let request = 0,
    watchdog = 0;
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
    video.cancelVideoFrameCallback(request);
    reset();
  }
  function expire() {
    if (!running || !filter) return;
    filter = null;
    o.onReading({ t: performance.now(), at: null });
    report("finger_lost");
    o.onFrame?.({ tip: null, markers: [], toImage: plane?.toImage ?? null });
  }
  function tick() {
    if (!running) return;
    request = video.requestVideoFrameCallback(tick);
    const t = performance.now();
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
      const markers = detectMarkers(context.getImageData(0, 0, width, height));
      for (const marker of markers) {
        for (const p of marker.corners) {
          p.x *= w / width;
          p.y *= h / height;
        }
      }
      if (!moved) ({ plane, moved } = updatePlane(plane, markers));
      let tip: SheetPoint | null = null;
      if (!plane) {
        selection = filter = null;
        report(moved ? "moved" : "need_markers");
      } else {
        const { toSheet, toImage } = plane;
        const { landmarks } = model.detectForVideo(video, t);
        const hands = landmarks.map((points) => {
          const point = (i: number) => toSheet({ x: points[i].x * w, y: points[i].y * h });
          return { tip: point(8), palm: point(9) };
        });
        const visible = hands.filter(({ tip: p }) =>
          p.x >= 0 && p.x <= SHEET.width && p.y >= 0 && p.y <= SHEET.height
        );
        selection = selectHand(selection, visible, t);
        if (selection?.seen === t) tip = toImage(selection.hand.tip);
        const raw = selection?.locked && selection.seen === t ? selection.hand.tip : null;
        filter = smooth(filter, raw, t).filter;
        report(filter ? "tracking" : selection?.locked ? "finger_lost" : "place_finger");
        window.clearTimeout(watchdog);
        if (filter) {
          const remaining = filter.t + timeout - performance.now();
          watchdog = window.setTimeout(expire, Math.max(0, remaining));
        }
      }
      o.onReading({ t, at: filter?.at ?? null });
      o.onFrame?.({ tip, markers: markers.map((m) => m.id), toImage: plane?.toImage ?? null });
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
      report("need_markers");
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
