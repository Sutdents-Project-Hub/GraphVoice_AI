import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  clearOpenAI, configureOpenAI, type OpenAISelection, type OpenAISettings, type OpenAIStatus,
} from "@/lib/api";

type Active = OpenAIStatus & { remaining: number; expires: number; message: string };

export function useSessionOpenAI(resetConsent: () => void) {
  const keyInput = useRef<HTMLInputElement>(null);
  const [active, setActive] = useState<Active>();
  const [pending, setPending] = useState(false);
  const [notice, setNotice] = useState("");
  const [canRetryClear, setCanRetryClear] = useState(false);
  const operation = useRef(0);
  const hasSettings = useRef(false);

  function discardInput() {
    if (keyInput.current) keyInput.current.value = "";
  }

  const clear = useCallback(async () => {
    discardInput();
    if (!hasSettings.current) return;
    const current = ++operation.current;
    resetConsent();
    setActive(undefined);
    setCanRetryClear(false);
    setPending(true);
    setNotice("正在清除本頁設定…");
    try {
      await clearOpenAI();
      if (operation.current !== current) return;
      hasSettings.current = false;
      setNotice("已清除本頁的 OpenAI 設定。");
    } catch {
      if (operation.current !== current) return;
      setCanRetryClear(true);
      setNotice("已停止使用。無法確認本機金鑰已清除，請重試或關閉後端服務。");
    } finally {
      if (operation.current === current) setPending(false);
    }
  }, [resetConsent]);

  useEffect(() => {
    function leave() { void clear(); }
    window.addEventListener("pagehide", leave);
    return () => window.removeEventListener("pagehide", leave);
  }, [clear]);

  const expires = active?.expires;
  useEffect(() => {
    if (!expires) return;
    const timer = window.setTimeout(() => {
      resetConsent();
      setActive(undefined);
      setNotice("本頁設定已到期。如需使用 OpenAI，請重新設定。");
    }, Math.max(0, expires - Date.now()));
    return () => window.clearTimeout(timer);
  }, [expires, resetConsent]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const input = keyInput.current;
    if (!input || pending || !input.reportValidity()) return;
    const form = new FormData(event.currentTarget);
    const model: OpenAISettings["model"] = form.get("model") === "gpt-5.4" ? "gpt-5.4" : "gpt-5.4-mini";
    const current = ++operation.current;
    resetConsent();
    hasSettings.current = true;
    setCanRetryClear(false);
    setPending(true);
    setNotice("正在設定本機服務…");
    const start = Date.now();
    try {
      // Keep the password out of React state, form serialization and URLs.
      const saving = configureOpenAI({ api_key: input.value, model, budget: Number(form.get("budget")) });
      input.value = "";
      const status = await saving;
      if (operation.current !== current) return;
      setActive({
        ...status, remaining: status.budget, expires: start + status.ttl_seconds * 1000,
        message: "已暫存，尚未測試金鑰。傳送前請逐次勾選同意。",
      });
      setNotice("");
    } catch {
      if (operation.current !== current) return;
      setCanRetryClear(true);
      setNotice("設定未確認，請檢查金鑰格式與本機服務，或清除設定。");
    } finally {
      if (operation.current === current) setPending(false);
    }
  }

  const selection: OpenAISelection | undefined = active && {
    id: active.config_id,
    feedback(remaining, outcome) {
      if (!remaining) resetConsent();
      const message = outcome === "completed" ? "已收到 OpenAI 回覆，數值仍由本機計算。"
        : outcome === "local" ? "本題只用本機規則，未送出。"
        : outcome === "failed" ? "OpenAI 未提供可用結果，已改用本機處理。"
        : "本頁設定已失效，本次只用本機處理。";
      setActive(previous => previous?.config_id === active.config_id
        ? { ...previous, remaining: Math.min(previous.remaining, remaining), message } : previous);
    },
  };
  return { active, selection, submit, pending, notice, keyInput, discardInput, canRetryClear, clear };
}

export function OpenAIPanel({ settings }: { settings: ReturnType<typeof useSessionOpenAI> }) {
  const { active, pending, notice, keyInput, clear, submit } = settings;
  const summary = useRef<HTMLElement>(null);
  return <div className="openai-panel">
    <details onToggle={event => {
      if (!event.currentTarget.open) settings.discardInput();
    }}>
      <summary ref={summary}>OpenAI 設定（選用）{active && ` · ${active.model} · 剩餘 ${active.remaining}／${active.budget} 次`}</summary>
      <div className="openai-body">
        <p>不設定也能查圖。勾選同意後，OpenAI 可協助比對圖片刻度，或在本機無法理解問題時辨識問意。錄音與朗讀不使用這把金鑰。</p>
        <p>請只用獲授權的圖片與文字，避免個資。OpenAI API 可能依用量收費。圖片和問句共用次數，失敗也計次，次數上限無法限制金額。</p>
        <p>程式只在本機後端記憶體暫存金鑰，限本頁，最長 30 分鐘。請勿讓瀏覽器儲存金鑰。離開前請清除設定，已送出的請求無法撤回。</p>
        {active ? <p>推理強度固定為 low。若要換金鑰、模型或重設次數，請先清除設定。</p> :
          <>
            <label>OpenAI API 金鑰
              <input type="password" ref={keyInput} autoComplete="off" autoCapitalize="none" spellCheck={false}
                required minLength={8} maxLength={512} pattern="[!-~]+" disabled={pending}
                onKeyDown={event => {
                  if (event.key === "Enter") event.currentTarget.closest("details")?.querySelector("form")?.requestSubmit();
                }} />
            </label>
          <form onSubmit={event => {
            void submit(event);
            summary.current?.focus();
          }} autoComplete="off">
            <div className="field-grid openai-fields">
              <label>模型（推理強度 low）
                <select name="model" disabled={pending}>
                  <option>gpt-5.4-mini</option>
                  <option>gpt-5.4</option>
                </select>
              </label>
              <label>本次上限（1 至 20 次）
                <input name="budget" type="number" required min={1} max={20} step={1} defaultValue={5} inputMode="numeric" disabled={pending} />
              </label>
            </div>
            <button className="small-primary" type="submit" disabled={pending}>暫存至本機，不測試金鑰</button>
          </form></>}
        {(active || settings.canRetryClear) && <button type="button" className="quiet-button" disabled={pending} onClick={() => {
          void clear();
          summary.current?.focus();
        }}>清除 OpenAI 設定</button>}
      </div>
    </details>
    <p role="status">{active ? active.message + (active.remaining ? "" : " 此設定已無可用次數，請先清除。") : notice}</p>
  </div>;
}
