import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

describe("出題頁", () => {
  it("網站版 public/practice.html 與 docs/delivery/graph-lab.html 內容一致", () => {
    const served = readFileSync(resolve(__dirname, "../public/practice.html"), "utf8");
    const source = readFileSync(resolve(__dirname, "../../docs/delivery/graph-lab.html"), "utf8");
    expect(served).toBe(source);
  });
});
