import { SHEET, type SheetPoint as Point, type FingerReading } from "./lesson";
import type { Marker } from "./markers";

type Transform = (p: Point) => Point;
export type Plane = { toSheet: Transform; toImage: Transform };
/** A plane plus the markers that fixed it, at the image positions they had then. */
export type Sheet = Plane & { markers: Marker[] };

function project([a, b, c, d, e, f, g, h, i]: number[]): Transform {
  return ({ x, y }) => ({
    x: (a * x + b * y + c) / (g * x + h * y + i),
    y: (d * x + e * y + f) / (g * x + h * y + i),
  });
}

// Least squares with h33 fixed to 1. Solve the eight normal equations by pivoting.
export function fit(from: Point[], to: Point[]): Plane | null {
  const rows = Array.from({ length: 8 }, () => Array<number>(9).fill(0));
  function add(row: number[]) {
    for (let j = 0; j < 8; j++) {
      for (let k = 0; k < 9; k++) rows[j][k] += row[j] * row[k];
    }
  }
  from.forEach(({ x, y }, i) => {
    const { x: u, y: v } = to[i];
    add([x, y, 1, 0, 0, 0, -x * u, -y * u, u]);
    add([0, 0, 0, x, y, 1, -x * v, -y * v, v]);
  });
  for (let i = 0; i < 8; i++) {
    for (let j = i + 1; j < 8; j++) {
      if (Math.abs(rows[j][i]) > Math.abs(rows[i][i])) [rows[i], rows[j]] = [rows[j], rows[i]];
    }
    const pivot = rows[i][i];
    if (Math.abs(pivot) < 1e-9) return null;
    for (let k = i; k < 9; k++) rows[i][k] /= pivot;
    for (let j = 0; j < 8; j++) {
      if (j === i) continue;
      const factor = rows[j][i];
      for (let k = i; k < 9; k++) rows[j][k] -= factor * rows[i][k];
    }
  }
  const [a, b, c, d, e, f, g, h] = rows.map((row) => row[8]);
  const inverse = [
    e - f * h,
    c * h - b,
    b * f - c * e,
    f * g - d,
    a - c * g,
    c * d - a * f,
    d * h - e * g,
    b * g - a * h,
    a * e - b * d,
  ];
  if (Math.abs(a * inverse[0] + b * inverse[3] + c * inverse[6]) < 1e-12) return null;
  return { toSheet: project([a, b, c, d, e, f, g, h, 1]), toImage: project(inverse) };
}

function printed(id: number): Point[] {
  const [x, y] = SHEET.marker.at[id],
    r = SHEET.marker.size / 2;
  return [
    { x: x - r, y: y - r },
    { x: x + r, y: y - r },
    { x: x + r, y: y + r },
    { x: x - r, y: y + r },
  ];
}

export const distance = (a: Point, b: Point) => Math.hypot(a.x - b.x, a.y - b.y);
function agrees(plane: Plane, m: Marker, tolerance = 1) {
  const expected = printed(m.id);
  return m.corners.every((p, i) => distance(plane.toSheet(p), expected[i]) <= tolerance);
}

// Markers bunched on one side leave the far side off by up to 6 mm, so both the left and the
// right edge of the sheet need two of their three.
const spread = (markers: Marker[]) =>
  [[0, 7, 6], [2, 3, 4]].every((edge) => markers.filter((m) => edge.includes(m.id)).length >= 2);

export function calibrate(markers: Marker[]): Sheet | null {
  if (!spread(markers)) return null;
  const solve = (group: Marker[]) =>
    fit(
      group.flatMap((m) => m.corners),
      group.flatMap((m) => printed(m.id)),
    );
  const all = solve(markers);
  if (all && markers.every((m) => agrees(all, m))) return { ...all, markers };
  // Deterministic consensus over triples, treating all corners of a marker as one vote.
  let best: Marker[] = [];
  for (let i = 0; i < markers.length; i++) {
    for (let j = 0; j < i; j++) {
      for (let k = 0; k < j; k++) {
        const plane = solve([markers[i], markers[j], markers[k]]);
        if (!plane) continue;
        const group = markers.filter((m) => agrees(plane, m));
        if (group.length > best.length) best = group;
      }
    }
  }
  const result = spread(best) ? solve(best) : null;
  return result && best.every((m) => agrees(result, m)) ? { ...result, markers: best } : null;
}

/** `seen` is true when at least one marker shows that the sheet is still where the plane says. */
export function updatePlane(previous: Sheet | null, markers: Marker[]): { plane: Sheet | null; moved: boolean; seen: boolean } {
  if (!previous) {
    const plane = calibrate(markers);
    return { plane, moved: false, seen: plane !== null };
  }
  const known = markers.filter((m) => previous.markers.some((old) => old.id === m.id));
  const judged = known.length ? known : markers;
  const errors = judged.filter((m) => !agrees(previous, m, 3)).length;
  // Keep a fixed reference to catch gradual drift. Ignore isolated false detections.
  if (errors > 0 && errors * 2 >= judged.length) return { plane: null, moved: true, seen: false };
  // A marker that was covered before sharpens the plane once.
  const more = known.length < markers.length
    ? calibrate([...previous.markers, ...markers.filter((m) => !known.includes(m))]) : null;
  const plane = more && more.markers.length > previous.markers.length ? more : previous;
  return { plane, moved: false, seen: judged.length > 0 };
}

export type Filter = { t: number; raw: Point; at: Point; velocity: Point };
export const timeout = 250;

// One Euro filter, timestamps in ms, cutoff in Hz and velocity in mm/s.
export function smooth(
  last: Filter | null,
  raw: Point | null,
  t: number,
): { filter: Filter | null; reading: FingerReading } {
  if (last && (t - last.t > timeout || t < last.t)) last = null;
  if (!raw) return { filter: last, reading: { t, at: last?.at ?? null } };
  const dt = last ? Math.max(1, t - last.t) / 1000 : 1;
  const blend = (a: number, b: number, hz: number) => a + (b - a) / (1 + 1 / (2 * Math.PI * hz * dt));
  const speed = (axis: "x" | "y") =>
    last ? blend(last.velocity[axis], (raw[axis] - last.raw[axis]) / dt, 1) : 0;
  const velocity = { x: speed("x"), y: speed("y") };
  const hz = 1.5 + 0.05 * Math.hypot(velocity.x, velocity.y);
  const at = last ? { x: blend(last.at.x, raw.x, hz), y: blend(last.at.y, raw.y, hz) } : raw;
  return { filter: { t, raw, at, velocity }, reading: { t, at } };
}
