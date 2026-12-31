import { expect, test } from "vitest";
import { SHEET, type SheetPoint } from "../lib/lesson";
import { calibrate, distance, smooth, updatePlane } from "../lib/touch-geometry";
import { hold, selectHand } from "../lib/hand-tracker";

function camera({ x, y }: SheetPoint) {
  const z = 1 + 0.0008 * x - 0.0004 * y;
  return { x: (3 * x + 0.2 * y + 30) / z, y: (-0.1 * x + 2.8 * y + 60) / z };
}
const markers = SHEET.marker.at.map(([x, y], id) => ({
  id,
  corners: [
    [-8, -8],
    [8, -8],
    [8, 8],
    [-8, 8],
  ].map(([dx, dy]) => camera({ x: x + dx, y: y + dy })),
}));
const shifted = markers.map((m) => ({ ...m, corners: m.corners.map((p) => ({ ...p, x: p.x + 40 })) }));

test("four markers recover a known perspective transform in both directions", () => {
  expect(calibrate(markers.slice(0, 3))).toBeNull();
  const plane = calibrate(markers.filter((m) => m.id % 2 === 0))!;
  for (const p of [
    { x: 42, y: 168 },
    { x: 137, y: 92 },
    { x: 297, y: 210 },
  ]) {
    expect(distance(plane.toSheet(camera(p)), p)).toBeLessThan(1e-6);
    expect(distance(plane.toImage(p), camera(p))).toBeLessThan(1e-6);
  }
});
test("exclude whole outliers, require four remaining markers", () => {
  const p = { x: 140, y: 60 };
  const plane = calibrate([...markers.slice(0, 4), shifted[4]])!;
  expect(distance(plane.toSheet(camera(p)), p)).toBeLessThan(1e-6);
  expect(calibrate([...markers.slice(0, 3), shifted[4]])).toBeNull();
});
test("occlusion retains the reference, visible drift invalidates it", () => {
  const plane = calibrate(markers);
  expect(plane).not.toBeNull();
  for (const visible of [[], markers.slice(2, 4), [shifted[0], ...markers.slice(1)]]) {
    expect(updatePlane(plane, visible).plane).toBe(plane);
  }
  expect(updatePlane(plane, shifted.slice(0, 2))).toEqual({ plane: null, moved: true });
});
test("One Euro holds without extrapolation and forgets after 250ms", () => {
  const first = smooth(null, { x: 5, y: 10 }, 0);
  const next = smooth(first.filter, { x: 20, y: 10 }, 50);
  expect(next.reading.at!.x).toBeGreaterThan(5);
  expect(next.reading.at!.x).toBeLessThan(20);
  expect(smooth(next.filter, null, 300).reading.at).toEqual(next.reading.at);
  expect(smooth(next.filter, null, 301).reading.at).toBeNull();
  expect(smooth(next.filter, { x: 45, y: 90 }, 301).reading.at).toEqual({ x: 45, y: 90 });
});
test("lock after a continuous second, preserve identity across ordering and loss", () => {
  const hand = (x: number) => ({ tip: { x, y: 168 }, palm: { x, y: 195 } });
  const student = hand(44),
    teacher = hand(180);
  expect(selectHand(null, [teacher], 0)).toBeNull();
  expect(selectHand(null, [student, hand(52)], 0)).toBeNull();
  let state = selectHand(null, [student, teacher], 0);
  for (let t = 100; t < 1000; t += 100) {
    state = selectHand(state, [teacher, student], t);
    expect(state?.locked).toBe(false);
  }
  state = selectHand(state, [student, teacher], 1000);
  expect(state?.locked).toBe(true);
  expect(selectHand(state, [teacher, hand(51)], 1050)?.hand.tip.x).toBe(51);
  expect(selectHand(state, [teacher], 1100)?.seen).toBe(1000);
  // A short loss keeps the identity: the same finger resumes nearby, the teacher never takes over.
  expect(selectHand(state, [teacher], 1251)?.seen).toBe(1000);
  expect(selectHand(state, [teacher, hand(60)], 4000)).toMatchObject({ locked: true, seen: 4000, hand: hand(60) });
  expect(selectHand(state, [hand(120)], 1200)?.seen).toBe(1000);
  expect(selectHand(state, [hand(120)], 1300)?.hand.tip.x).toBe(120);
  expect(selectHand(state, [teacher, hand(120)], 1300)?.seen).toBe(1000);
  expect(selectHand(state, [teacher], 1001 + hold)).toBeNull();
});
