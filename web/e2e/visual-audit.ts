import type { Page } from "@playwright/test";

// 版面品質檢查：在瀏覽器裡實際量測每一行文字與圖示位置，而不是只看截圖。
// - 孤字：一段文字換行後最後一行只剩 1–2 個字（含標點）
// - 行首禁則：行首出現 ，。、；：？！）」 這類不該起頭的標點
// - 圖示對齊：同一個控制項內的 svg 圖示與單行文字垂直中心差超過 2px
// - 文字溢出：文字超出自身容器（非捲動區）
// - 破圖：img 載入失敗
// - 整頁水平捲動
export type VisualIssue = { kind: string; where: string; detail: string };

export async function auditVisual(page: Page): Promise<VisualIssue[]> {
  return page.evaluate(() => {
    const issues: { kind: string; where: string; detail: string }[] = [];
    const closing = new Set("，。、；：？！）」』〉》,.;:?!)%".split(""));
    const describe = (el: Element) => {
      const name = el.getAttribute("aria-label") || (el.textContent || "").trim().replace(/\s+/g, " ").slice(0, 32);
      const cls = typeof el.className === "string" && el.className ? `.${el.className.trim().split(/\s+/).join(".")}` : "";
      return `${el.tagName.toLowerCase()}${cls}「${name}」`;
    };
    const visible = (el: Element) => {
      const style = getComputedStyle(el);
      if (style.visibility === "hidden" || style.display === "none" || Number(style.opacity) === 0) return false;
      const rect = el.getBoundingClientRect();
      return rect.width > 0 && rect.height > 0;
    };
    const skipped = (el: Element) => Boolean(el.closest("[aria-hidden='true'], svg, script, style, .visually-hidden, noscript, textarea, option"));
    const blockOf = (node: Node) => {
      let el = node.parentElement;
      while (el && getComputedStyle(el).display.startsWith("inline") && el.parentElement) el = el.parentElement;
      return el;
    };

    // 依區塊收集每個字的行位置。
    const blocks = new Map<Element, { top: number; ch: string }[]>();
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    const range = document.createRange();
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const parent = node.parentElement;
      if (!parent || skipped(parent) || !visible(parent)) continue;
      const value = node.textContent ?? "";
      if (!value.trim()) continue;
      const block = blockOf(node);
      if (!block) continue;
      const list = blocks.get(block) ?? [];
      for (let i = 0; i < value.length; i++) {
        const ch = value[i];
        if (/\s/.test(ch)) continue;
        range.setStart(node, i);
        range.setEnd(node, i + 1);
        const rect = range.getClientRects()[0];
        if (!rect || rect.width === 0) continue;
        list.push({ top: rect.top + rect.height / 2, ch });
      }
      blocks.set(block, list);
    }
    for (const [block, chars] of blocks) {
      if (chars.length < 3) continue;
      const lines: { top: number; text: string }[] = [];
      for (const item of chars) {
        const line = lines.find((l) => Math.abs(l.top - item.top) < 4);
        if (line) line.text += item.ch;
        else lines.push({ top: item.top, text: item.ch });
      }
      if (lines.length < 2) continue;
      lines.sort((a, b) => a.top - b.top);
      const last = lines[lines.length - 1].text;
      const isCode = Boolean(block.closest("code, pre"));
      if ([...last].length <= 2 && !isCode) issues.push({ kind: "orphan", where: describe(block), detail: `最後一行只有「${last}」` });
      for (const line of lines.slice(1)) {
        if (closing.has(line.text[0])) issues.push({ kind: "line-start-punct", where: describe(block), detail: `行首是「${line.text.slice(0, 6)}」` });
      }
    }

    // 圖示與文字對齊
    for (const control of document.querySelectorAll("button, a, label, .status-tag, .mode-tag, .quality-mark, [data-align-check]")) {
      if (!visible(control) || control.closest("[aria-hidden='true']")) continue;
      const icon = [...control.querySelectorAll("svg, [data-icon]")].find((el) => visible(el) && !el.closest(".graph-media"));
      if (!icon) continue;
      const textNodes: Text[] = [];
      const tw = document.createTreeWalker(control, NodeFilter.SHOW_TEXT);
      for (let n = tw.nextNode(); n; n = tw.nextNode()) if ((n.textContent ?? "").trim() && !n.parentElement?.closest("svg, [data-icon], .visually-hidden")) textNodes.push(n as Text);
      if (!textNodes.length) continue;
      range.selectNodeContents(textNodes[0]);
      const rects = [...range.getClientRects()];
      if (rects.length !== 1) continue;
      const iconRect = icon.getBoundingClientRect();
      const diff = Math.abs(iconRect.top + iconRect.height / 2 - (rects[0].top + rects[0].height / 2));
      if (diff > 2) issues.push({ kind: "icon-misaligned", where: describe(control), detail: `圖示與文字中心差 ${diff.toFixed(1)}px` });
    }

    // 文字溢出容器
    for (const el of document.querySelectorAll("body *")) {
      if (skipped(el) || !visible(el)) continue;
      const style = getComputedStyle(el);
      if (["auto", "scroll"].includes(style.overflowX) || el.closest(".table-scroll, .graph-frame")) continue;
      if (!["block", "flex", "grid", "inline-flex", "inline-block", "inline-grid"].includes(style.display)) continue;
      if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0 && el.children.length === 0) {
        issues.push({ kind: "text-overflow", where: describe(el), detail: `內容寬 ${el.scrollWidth}px > 容器 ${el.clientWidth}px` });
      }
    }

    for (const img of document.querySelectorAll("img")) {
      if (img.complete && img.naturalWidth === 0 && visible(img)) issues.push({ kind: "broken-image", where: describe(img), detail: img.src.slice(0, 80) });
    }
    if (document.documentElement.scrollWidth > document.documentElement.clientWidth + 1) {
      issues.push({ kind: "page-overflow", where: "html", detail: `scrollWidth ${document.documentElement.scrollWidth} > ${document.documentElement.clientWidth}` });
    }
    return issues;
  });
}
