import { expect, test } from "vitest";
import { SHEET, type SheetPoint } from "../lib/lesson";
import { calibrate, distance, smooth, updatePlane } from "../lib/touch-geometry";
import { brighten, hold, selectHand, settle, start } from "../lib/hand-tracker";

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
  const plane = calibrate([...markers.slice(0, 4), markers[7], shifted[4]])!;
  expect(distance(plane.toSheet(camera(p)), p)).toBeLessThan(1e-6);
  expect(calibrate([...markers.slice(0, 3), shifted[4]])).toBeNull();
});
test("occlusion retains the reference, visible drift invalidates it", () => {
  const plane = calibrate(markers);
  expect(plane).not.toBeNull();
  for (const visible of [[], markers.slice(2, 4), [shifted[0], ...markers.slice(1)]]) {
    expect(updatePlane(plane, visible).plane).toBe(plane);
  }
  expect(updatePlane(plane, shifted.slice(0, 2))).toMatchObject({ plane: null, moved: true });
  // One side alone could hide a turned or stretched sheet; it takes a marker from either edge.
  for (const ids of [[], [0], [0, 6, 7], [1, 2, 3, 4]]) {
    expect(updatePlane(plane, ids.map((id) => markers[id]))).toMatchObject({ plane, sure: false });
  }
  expect(updatePlane(plane, [markers[7], markers[2]]).sure).toBe(true);
  // The sheet turned around one marker: the markers it was not aligned with count as well.
  const turned = markers.map((m, id) => ({ id, corners: [[-8, -8], [8, -8], [8, 8], [-8, 8]].map(([dx, dy]) => {
    const [x, y] = SHEET.marker.at[id], a = Math.PI / 36, u = x + dx - 14, v = y + dy - 14;
    return camera({ x: 14 + u * Math.cos(a) - v * Math.sin(a), y: 14 + u * Math.sin(a) + v * Math.cos(a) });
  }) }));
  const partial = calibrate([0, 2, 3, 7].map((id) => markers[id]))!;
  expect(updatePlane(partial, [0, 1, 4, 5, 6].map((id) => turned[id]))).toMatchObject({ plane: null, moved: true });
});
test("markers on one side only cannot fix the sheet; later ones sharpen it", () => {
  const pick = (...ids: number[]) => ids.map((id) => markers[id]);
  for (const ids of [[1, 2, 3, 4], [0, 1, 6, 7], [0, 1, 2, 3], [0, 1, 2, 4]]) {
    expect(calibrate(pick(...ids))).toBeNull();
  }
  // Corner noise of about half a pixel, then the bottom row comes into view.
  const noisy = markers.map((m) => ({
    ...m, corners: m.corners.map((p, i) => ({ x: p.x + Math.sin(m.id * 5 + i) / 2, y: p.y + Math.cos(m.id * 3 + i * 2) / 2 })),
  }));
  const rough = calibrate(noisy.filter((m) => [0, 2, 3, 7].includes(m.id)))!;
  const { plane: fine, moved } = updatePlane(rough, noisy);
  const error = (plane: typeof rough) => distance(plane.toSheet(camera(start)), start);
  expect(moved).toBe(false);
  expect(fine!.markers).toHaveLength(8);
  expect(error(fine!)).toBeLessThan(error(rough));
  expect(updatePlane(fine, noisy).plane).toBe(fine);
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
  const hand = (x: number) => ({ tip: { x, y: start.y }, palm: { x, y: start.y + 27 } });
  const student = hand(30),
    teacher = hand(180);
  expect(selectHand(null, [teacher], 0)).toBeNull();
  expect(selectHand(null, [student, hand(38)], 0)).toBeNull();
  let state = selectHand(null, [student, teacher], 0);
  for (let t = 100; t < 1000; t += 100) {
    state = selectHand(state, [teacher, student], t);
    expect(state?.locked).toBe(false);
  }
  state = selectHand(state, [student, teacher], 1000);
  expect(state?.locked).toBe(true);
  expect(selectHand(state, [teacher, hand(37)], 1050)?.hand.tip.x).toBe(37);
  expect(selectHand(state, [teacher], 1100)?.seen).toBe(1000);
  // A short loss keeps the identity: the same finger resumes nearby, the teacher never takes over.
  expect(selectHand(state, [teacher], 1251)?.seen).toBe(1000);
  const back = (hands: (t: number) => ReturnType<typeof hand>[], from: number) => {
    let next = state;
    for (let t = from; t <= from + settle + 50; t += 50) next = selectHand(next, hands(t), t);
    return next;
  };
  expect(back(() => [teacher, hand(46)], 4000)).toMatchObject({ locked: true, seen: 4050 + settle, hand: hand(46) });
  expect(selectHand(state, [hand(106)], 1200)?.seen).toBe(1000);
  // Farther away it must be alone, and must stay for a moment before its position counts.
  expect(selectHand(state, [hand(106)], 1300)?.seen).toBe(1000);
  expect(back(() => [hand(106)], 1300)?.hand.tip.x).toBe(106);
  expect(back(() => [teacher, hand(106)], 1300)?.seen).toBe(1000);
  expect(back((t) => (t === 1450 ? [] : [hand(106)]), 1300)?.seen).toBe(1000);
  // Someone else shows up alone, but the learner returns before that hand has settled.
  expect(back((t) => (t < 1350 ? [hand(106)] : [hand(106), hand(30)]), 1300)?.hand.tip.x).toBe(30);
  // Three frames a second is slow, not a finger that left.
  let slow = state;
  for (let t = 1330; t <= 2320; t += 330) slow = selectHand(slow, [hand(30 + (t - 1000) / 40)], t);
  expect(slow?.seen).toBe(2320);
  // After such a gap a jump to where only the other hand is does not move the lock.
  expect(selectHand(selectHand(state, [hand(60)], 1300), [hand(30), hand(60)], 1350)?.hand.tip.x).toBe(30);
  // A helper pointing from the side, or a much larger hand held above the sheet, is not the learner.
  const side = { tip: { x: 40, y: start.y }, palm: { x: 67, y: start.y + 2 } };
  const large = { tip: { x: 40, y: start.y - 20 }, palm: { x: 40, y: start.y + 40 } };
  for (const other of [side, large]) expect(back(() => [other], 1300)?.seen).toBe(1000);
  expect(selectHand(state, [teacher], 1001 + hold)).toBeNull();
});
test("resting on the start ring measures how far the detected tip sits from the touching spot", () => {
  const rest = (x: number, y: number) => {
    const hand = { tip: { x: start.x + x, y: start.y + y }, palm: { x: start.x, y: start.y + 90 } };
    let state = selectHand(null, [hand], 0);
    for (let t = 100; t <= 1000; t += 100) state = selectHand(state, [hand], t);
    return state!;
  };
  expect(rest(1, -6)).toMatchObject({ locked: true, bias: { x: 1, y: -6 } });
  // Beyond 15 mm it is more likely a misplaced finger than a detector offset.
  expect(Math.hypot(...Object.values(rest(0, -19).bias))).toBeCloseTo(15);
  // Set once: moving on does not change it, and a fresh start measures again.
  const state = rest(2, -5);
  const moved = { tip: { x: start.x + 14, y: start.y - 8 }, palm: { x: start.x + 12, y: start.y + 87 } };
  expect(selectHand(state, [moved], 1050)?.bias).toEqual({ x: 2, y: -5 });
  expect(selectHand(state, [{ ...moved, tip: { ...start } }], 1001 + hold)?.bias).toEqual({ x: 0, y: 0 });
});
test("the start ring locks on a slow computer too", () => {
  const hand = { tip: { ...start }, palm: { x: start.x, y: start.y + 60 } };
  let state = selectHand(null, [hand], 0);
  for (let t = 300; t <= 1200; t += 300) state = selectHand(state, [hand], t);
  expect(state?.locked).toBe(true);
});
test("only a dark frame is brightened, and its grain is evened out", () => {
  const frame = (level: number) => ({ width: 60, data: new Uint8ClampedArray(60 * 60 * 4).map((_, i) => (i % 4 === 3 ? 255 : level + ((i >> 2) % 2 ? 10 : -10))) });
  expect(brighten(frame(200))).toBeNull();
  const out = brighten(frame(80))!;
  const middle = 4 * (30 * 60 + 30);
  expect(out[middle]).toBeGreaterThan(170);
  expect(Math.abs(out[middle] - out[middle + 4])).toBeLessThan(4);
});
