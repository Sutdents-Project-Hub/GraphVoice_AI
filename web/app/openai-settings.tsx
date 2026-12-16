import { VoiceCheck } from "./voice-check";
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import {
  ApiError, type DesktopPlatform, clearOpenAI, configureOpenAI, type OpenAISelection, type OpenAISettings, type OpenAIStatus,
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

  function skipSetup() {
    discardInput();
    setNotice(canRetryClear ? "已進入離線模式。若要確認暫存金鑰已移除，請清除設定或結束程式。" : "");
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

  async function submit(event: FormEvent<HTMLFormElement>, onSaved?: () => void) {
    event.preventDefault();
    const input = keyInput.current;
    if (!input || pending) return;
    if (!/^sk-[!-~]{5,509}$/.test(input.value)) {
      setNotice("請輸入以 sk- 開頭、長度為 8 至 512 個半形字元且不含空白的金鑰。");
      input.focus();
      return;
    }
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
      // Keep the key out of React state, form serialization and URLs.
      const saving = configureOpenAI({ api_key: input.value, model, budget: Number(form.get("budget")) });
      input.value = "";
      const status = await saving;
      if (operation.current !== current) return;
      setActive({
        ...status, remaining: status.budget, expires: start + status.ttl_seconds * 1000,
        message: "已暫存，尚未測試金鑰。傳送前請逐次勾選同意。",
      });
      setNotice("");
      onSaved?.();
    } catch (error) {
      if (operation.current !== current) return;
      setCanRetryClear(true);
      setNotice(error instanceof ApiError
        ? error.status === 429 ? "本機暫存已滿，請稍後再試。"
          : error.status === 403 ? "本機服務拒絕此來源，請使用程式開啟的分頁。"
          : "本機服務拒絕設定，請檢查金鑰格式、模型和次數上限。"
        : "無法確認本機服務是否已暫存金鑰，請重試或清除設定。");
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
  return { active, selection, submit, pending, notice, keyInput, discardInput, skipSetup, canRetryClear, clear };
}

export function OpenAIPanel({ settings }: { settings: ReturnType<typeof useSessionOpenAI> }) {
  const { active, pending, notice, clear } = settings;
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
          <SettingsFields settings={settings} onSubmit={() => summary.current?.focus()} />}
        {(active || settings.canRetryClear) && <button type="button" className="quiet-button" disabled={pending} onClick={() => {
          void clear();
          summary.current?.focus();
        }}>清除 OpenAI 設定</button>}
      </div>
    </details>
    <p id="key-status" role="status">{active ? active.message + (active.remaining ? "" : " 此設定已無可用次數，請先清除。") : notice}</p>
  </div>;
}

type Settings = ReturnType<typeof useSessionOpenAI>;

function SettingsFields({ settings, onStart, onSubmit }: {
  settings: Settings;
  onStart?: () => void;
  onSubmit?: () => void;
}) {
  const { keyInput, pending, submit } = settings;
  const form = useRef<HTMLFormElement>(null);
  return <>
    <label>OpenAI API 金鑰
      <input type="password" ref={keyInput} autoComplete="off" autoCapitalize="none"
        autoCorrect="off" spellCheck={false} disabled={pending} aria-required="true"
        aria-describedby={onStart ? "key-info key-status" : "key-status"}
        onCopy={event => event.preventDefault()} onCut={event => event.preventDefault()}
        onKeyDown={event => {
          if (event.key === "Enter" && !event.nativeEvent.isComposing) form.current?.requestSubmit();
        }} />
    </label>
    <form ref={form} onSubmit={event => {
      void submit(event, onStart);
      onSubmit?.();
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
      <div className="key-actions">
        <button className="small-primary" type="submit" disabled={pending} aria-describedby={onStart ? "key-info" : undefined}>
          {onStart ? "設定並開始" : "暫存至本機，不測試金鑰"}
        </button>
        {onStart && <button className="quiet-button" type="button" disabled={pending} aria-describedby="offline-info"
          onClick={() => { settings.skipSetup(); onStart(); }}>先不用，直接開始</button>}
      </div>
    </form>
  </>;
}

export function FirstRun({ settings, onStart, platform }: { settings: Settings; onStart: () => void; platform: DesktopPlatform }) {
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, []);
  return <main className="first-run openai-panel openai-body">
    <p className="eyebrow">GraphVoice · 數理圖表語音助手</p>
    <h1 tabIndex={-1} ref={heading} aria-describedby="offline-info">設定 OpenAI API 金鑰（選用）</h1>
    <p id="offline-info">跳過即可離線讀圖、查值、找交點、聽圖、教師核對及使用本機 Whisper 語音轉寫。之後可在工作台展開「OpenAI 設定」。</p>
    <p id="key-info">設定時不測試金鑰。每次勾選同意後，OpenAI 才能協助比對圖片刻度或辨識本機無法理解的問句。<strong>費用由金鑰所屬帳號負擔。</strong></p>
    <p>金鑰只暫存在本機程式記憶體，關閉程式或 30 分鐘後失效。圖片和問題共用次數，失敗也計次，上限無法限制金額。</p>
    <SettingsFields settings={settings} onStart={onStart} />
    <p id="key-status" role={settings.pending ? "status" : "alert"}>{settings.notice}</p>
    {settings.canRetryClear && <button type="button" className="quiet-button" onClick={() => void settings.clear()}>清除 OpenAI 設定</button>}
    <VoiceCheck platform={platform} />
  </main>;
}
