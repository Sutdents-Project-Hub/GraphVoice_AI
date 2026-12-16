"use client";

import { useState, useSyncExternalStore, type FormEvent } from "react";
import { ApiError, unlock } from "@/lib/api";
import { Icon } from "../icons";

// Server HTML and the first hydration render must both be inert.
const subscribe = () => () => {};

export default function UnlockPage() {
  const hydrated = useSyncExternalStore(subscribe, () => true, () => false);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!hydrated || !password || busy) return;
    setBusy(true);
    setPassword("");
    setError("");
    try {
      await unlock(password);
      window.location.replace("/");
    } catch (reason) {
      const status = reason instanceof ApiError ? reason.status : undefined;
      setError(reason instanceof ApiError && reason.code === "LOCAL_ONLY" ? reason.message :
        status === 403 ? "密碼不正確，請重新輸入。" : status === 429 ? "嘗試次數太多，請稍後再試。" : "無法解鎖，請稍後再試。");
      setBusy(false);
      document.getElementById("password")?.focus();
    }
  }

  return <main className="unlock">
    <div className="brand"><span className="brand-mark"><Icon name="chart" /></span>GraphVoice</div>
    <h1>數理圖表語音助手</h1>
    <p className="unlock-help">請輸入老師提供的密碼。</p>
    {!hydrated && <p role="status">正在載入解鎖表單…</p>}
    <form method="post" onSubmit={submit} aria-busy={!hydrated || busy}>
      <label htmlFor="password">工作台密碼</label>
      <input id="password" type="password" disabled={!hydrated} required autoComplete="off" value={password}
        onChange={event => setPassword(event.target.value)} readOnly={busy} />
      {error && <p role="alert">{error}</p>}
      <button type="submit" className="primary-button" disabled={!hydrated} aria-disabled={!hydrated || busy}>{busy ? "正在解鎖…" : "解鎖工作台"}<Icon name="right" /></button>
    </form>
  </main>;
}
