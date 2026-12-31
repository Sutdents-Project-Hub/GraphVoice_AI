import { expect, test } from "vitest";
import { detectMarkers } from "../lib/markers";

// Direct rows of cv2.aruco.generateImageMarker(DICT_4X4_50, id, 6) / 255, excluding border.
const rows = [
  "1011 0101 0011 0010",
  "0000 1111 1001 1010",
  "0011 0011 0010 1101",
  "1001 1001 0100 0110",
  "0101 0100 1001 1110",
  "0111 1001 1100 1101",
  "1001 1110 0010 1110",
  "1100 0100 1111 0010",
];
function fixture(turns: number, ids: number[]) {
  const width = 640,
    height = 360,
    data = new Uint8ClampedArray(width * height * 4).fill(255);
  ids.forEach((id, i) => {
    const bits = rows[id].replaceAll(" ", "");
    for (let y = 0; y < 48; y++)
      for (let x = 0; x < 48; x++) {
        const r = Math.floor(y / 8) - 1,
          c = Math.floor(x / 8) - 1;
        if (r >= 0 && r < 4 && c >= 0 && c < 4 && bits[r * 4 + c] === "1") continue;
        let u = x,
          v = y;
        for (let j = 0; j < turns; j++) [u, v] = [47 - v, u];
        const pixel = (60 + 150 * (i % 4) + u + (60 + 160 * Math.floor(i / 4) + v) * width) * 4;
        data.fill(0, pixel, pixel + 3);
      }
  });
  return { width, height, data } as ImageData;
}
test.each([0, 1, 2, 3])("OpenCV ids and printed corner order, %i quarter turns", (turns) => {
  const found = detectMarkers(
    fixture(
      turns,
      rows.map((_, id) => id),
    ),
  );
  expect(found.map((m) => m.id)).toEqual([0, 1, 2, 3, 4, 5, 6, 7]);
  const corners = [
    { x: 60, y: 60 },
    { x: 107, y: 60 },
    { x: 107, y: 107 },
    { x: 60, y: 107 },
  ];
  expect(found[0].corners).toEqual([...corners.slice(turns), ...corners.slice(0, turns)]);
});
test("reject duplicate ids and blank images", () => {
  expect(detectMarkers(fixture(0, [0, 0]))).toEqual([]);
  expect(detectMarkers(fixture(0, []))).toEqual([]);
});
