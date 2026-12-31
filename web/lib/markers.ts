import type { SheetPoint as Point } from "./lesson";
import { fit } from "./touch-geometry";

// Clockwise from the printed top left, independent of camera roll.
export type Marker = { id: number; corners: Point[] };
// OpenCV aruco.generateImageMarker(DICT_4X4_50, id, 6), inner bits in row order.
const codes = [0xb532, 0x0f9a, 0x332d, 0x9946, 0x549e, 0x79cd, 0x9e2e, 0xc4f2];

function decode(corners: Point[], dark: Uint8Array, width: number): Marker | null {
  const map = fit(
    [
      { x: 0, y: 0 },
      { x: 6, y: 0 },
      { x: 6, y: 6 },
      { x: 0, y: 6 },
    ],
    corners,
  );
  if (!map) return null;
  let bits: number[] = [];
  for (let row = 0; row < 6; row++) {
    for (let col = 0; col < 6; col++) {
      const { x, y } = map.toSheet({ x: col + 0.5, y: row + 0.5 });
      const white = dark[Math.round(y) * width + Math.round(x)] ? 0 : 1;
      if (!row || !col || row === 5 || col === 5) {
        if (white) return null;
      } else bits.push(white);
    }
  }
  for (let rotation = 0; rotation < 4; rotation++) {
    const id = codes.indexOf(bits.reduce((n, bit) => n * 2 + bit, 0));
    if (id >= 0) return { id, corners: [...corners.slice(rotation), ...corners.slice(0, rotation)] };
    bits = bits.map((_, i) => bits[4 * (i % 4) + 3 - Math.floor(i / 4)]);
  }
  return null;
}

// Adaptive threshold using local means so a shadow need not cover the whole sheet.
function threshold({ data, width: w, height: h }: ImageData) {
  const stride = w + 1,
    radius = Math.max(12, Math.round(Math.max(w, h) / 30));
  const gray = new Uint8Array(w * h),
    dark = new Uint8Array(w * h);
  const integral = new Float64Array(stride * (h + 1));
  for (let y = 0; y < h; y++) {
    let sum = 0;
    for (let x = 0; x < w; x++) {
      const i = y * w + x,
        j = y * stride + x + 1;
      gray[i] = (data[4 * i] + 2 * data[4 * i + 1] + data[4 * i + 2]) >> 2;
      sum += gray[i];
      integral[j + stride] = integral[j] + sum;
    }
  }
  for (let y = 0; y < h; y++) {
    const top = Math.max(0, y - radius),
      bottom = Math.min(h, y + radius + 1);
    for (let x = 0; x < w; x++) {
      const l = Math.max(0, x - radius),
        r = Math.min(w, x + radius + 1);
      const sum =
        integral[bottom * stride + r] -
        integral[bottom * stride + l] -
        integral[top * stride + r] +
        integral[top * stride + l];
      if ((gray[y * w + x] + 18) * (r - l) * (bottom - top) < sum) dark[y * w + x] = 1;
    }
  }
  return dark;
}

export function detectMarkers(frame: ImageData): Marker[] {
  const w = frame.width,
    dark = threshold(frame),
    size = dark.length;
  const queue = new Int32Array(size);
  const found = new Map<number, Marker | null>();
  for (let start = 0; start < size; start++) {
    if (dark[start] !== 1) continue;
    queue[0] = start;
    dark[start] = 2;
    let count = 1,
      edge = false;
    for (let k = 0; k < count; k++) {
      const i = queue[k];
      if (i % w === 0 || i % w === w - 1 || i < w || i >= size - w) {
        edge = true;
        continue;
      }
      for (const j of [i - w, i + w, i - 1, i + 1]) {
        if (dark[j] === 1) {
          dark[j] = 2;
          queue[count++] = j;
        }
      }
    }
    if (edge || count < 70 || count > size / 6) continue;
    // Find a diagonal, then the extremes on either side.
    function extreme(score: (x: number, y: number) => number) {
      let best = -Infinity,
        index = 0;
      for (let i = 0; i < count; i++) {
        const p = queue[i],
          s = score(p % w, Math.floor(p / w));
        if (s > best) {
          best = s;
          index = p;
        }
      }
      return { x: index % w, y: Math.floor(index / w) };
    }
    const far = (p: Point) => extreme((x, y) => (x - p.x) ** 2 + (y - p.y) ** 2);
    const a = far({ x: start % w, y: Math.floor(start / w) }),
      c = far(a);
    const side = (x: number, y: number) => (x - a.x) * (c.y - a.y) - (y - a.y) * (c.x - a.x);
    const b = extreme(side),
      d = extreme((x, y) => -side(x, y));
    const area = (side(b.x, b.y) - side(d.x, d.y)) / 2;
    if (area < 100 || count < area * 0.32 || count > area * 1.15) continue;
    const marker = decode([a, b, c, d], dark, w);
    if (marker) found.set(marker.id, found.has(marker.id) ? null : marker);
  }
  return [...found.values()].filter((m): m is Marker => m !== null);
}
