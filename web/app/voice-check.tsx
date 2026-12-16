import { useEffect, useRef, useState } from "react";
import { ApiError, installDesktopVoice, type DesktopPlatform } from "@/lib/api";

export function localTaiwanVoice() {
  return window.speechSynthesis?.getVoices().find(voice =>
    voice.localService && /^zh-(?:TW|Hant-TW)$/i.test(voice.lang));
}

const pendingInstall = "可能仍在安裝，本次執行不再啟動安裝。請稍候並檢查系統設定，或重新開機後再試。";

const errors: Record<string, string> = {
  VOICE_CANCELLED: "已取消管理員授權，未安裝語音。",
  VOICE_NETWORK: "無法連線至 Windows Update，請檢查網路後再試。",
  VOICE_PENDING: pendingInstall,
  VOICE_TIMEOUT: "系統回應逾時，請先檢查系統設定再決定是否重試。",
  CAPACITY: "系統仍在處理前一次要求，請稍候。",
};

export function VoiceCheck({ platform }: { platform: DesktopPlatform }) {
  const [voice, setVoice] = useState<SpeechSynthesisVoice | null>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const preview = useRef<SpeechSynthesisUtterance | null>(null);
  const [playing, setPlaying] = useState(false);

  useEffect(() => {
    const synth = window.speechSynthesis;
    function check(final = false) {
      const found = localTaiwanVoice();
      if (found || final) setVoice(found ?? null);
    }
    const update = () => check(true);
    synth?.addEventListener?.("voiceschanged", update);
    const timeout = window.setTimeout(update, 2000);
    check();
    return () => {
      window.clearTimeout(timeout);
      synth?.removeEventListener?.("voiceschanged", update);
      if (preview.current) {
        preview.current = null;
        synth.cancel();
      }
    };
  }, []);

  function listen() {
    if (preview.current) {
      preview.current = null;
      window.speechSynthesis.cancel();
      setPlaying(false);
      setMessage("已停止試聽。");
      return;
    }
    if (!voice) return;
    const sample = new SpeechSynthesisUtterance("交點大約在 x 等於負二點五。");
    sample.lang = voice.lang;
    sample.voice = voice;
    preview.current = sample;
    setPlaying(true);
    setMessage("正在試聽。");
    const finish = (event: Event) => {
      if (preview.current !== sample) return;
      preview.current = null;
      setPlaying(false);
      setMessage(event.type === "end" ? "試聽結束。" : "無法播放，請檢查系統語音設定。");
    };
    sample.onend = finish;
    sample.onerror = finish;
    try {
      window.speechSynthesis.speak(sample);
    } catch {
      finish(new Event("error"));
    }
  }

  async function install() {
    setBusy(true);
    setMessage("等待系統回應，仍可直接進入工作台。");
    try {
      const status = await installDesktopVoice();
      setMessage(status === "settings_opened" ? "已要求開啟系統設定，請依頁面步驟下載語音。"
        : status === "restart_required" ? "系統要求重新啟動電腦，請先儲存工作。"
        : status === "installed" ? "安裝指令已完成，請結束程式並關閉所有瀏覽器視窗後，重新開啟 GraphVoice 檢查語音。"
        : "無法確認結果，請檢查系統設定。");
    } catch (error) {
      const code = error instanceof ApiError ? error.code : undefined;
      if (platform === "windows" && code === "VOICE_TIMEOUT") {
        setMessage(pendingInstall);
        return;
      }
      setMessage((code && errors[code])
        || "系統操作失敗，請檢查網路與系統權限，或手動開啟系統設定。");
    } finally {
      setBusy(false);
    }
  }

  return <section className="voice-check" aria-labelledby="voice-heading">
    <h2 id="voice-heading">台灣中文語音檢查</h2>
    <p role="status" aria-live="polite">{voice === undefined ? "正在檢查本機語音…"
      : voice ? "可用的本機語音：" + voice.name : "瀏覽器未找到本機台灣中文語音。"}
      {" "}{message}</p>
    {voice && <button type="button" className="quiet-button" onClick={listen}>{playing ? "停止試聽" : "試聽"}</button>}
    {voice === null && <>
      {platform === "windows" && <p id="voice-steps">安裝需連網，Windows 會要求系統管理員確認。完成後請結束程式，關閉所有瀏覽器視窗後重新開啟 GraphVoice。</p>}
      {platform === "macos" && <p id="voice-steps">在「系統設定」選「輔助使用」→「閱讀與朗讀」（部分版本稱「朗讀內容」）→「系統聲音」，開啟管理聲音，下載「中文（台灣）」的美佳。完成後請重新整理。</p>}
      {(platform === "windows" || platform === "macos") && <button className="quiet-button" type="button"
        aria-describedby="voice-steps" aria-disabled={busy} onClick={() => { if (!busy) void install(); }}>
        {platform === "windows" ? "安裝台灣中文語音" : "開啟系統語音設定"}
      </button>}
      <p>{platform === "linux" && "Linux 版未內建台灣中文語音。"}可直接開始，閱讀答案文字或使用螢幕閱讀器。</p>
    </>}
  </section>;
}
