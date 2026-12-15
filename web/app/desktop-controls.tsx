"use client";

import { useState } from "react";

export default function DesktopControls() {
  const [message, setMessage] = useState("");
  async function stop() {
    if (!window.confirm("確定結束 GraphVoice 嗎？本次程式的圖表、問答與暫存設定將一併清除。")) return;
    try {
      const response = await fetch("/desktop/stop", { method: "POST", headers: { "X-GraphVoice-Exit": "1" } });
      if (!response.ok) throw new Error();
      window.location.replace("about:blank");
    } catch {
      setMessage("無法確認程式是否已結束，請關閉分頁並檢查啟動視窗。");
    }
  }
  return (
    <footer style={{ display: "flex", justifyContent: "center", alignItems: "center", flexWrap: "wrap", gap: "1rem", padding: "1.5rem" }}>
      <span>桌面版 · 30 分鐘沒有請求會自動結束，請重新開啟程式。</span>
      <a href="/practice.html" target="_blank" rel="noopener">開啟出題頁（新分頁）</a>
      <a href="/notices.txt" target="_blank" rel="noopener">套件授權（新分頁）</a>
      <button type="button" className="quiet-button" onClick={stop}>結束程式</button>
      <span role="status">{message}</span>
    </footer>
  );
}
