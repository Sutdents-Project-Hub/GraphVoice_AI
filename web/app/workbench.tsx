"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import Link from "next/link";
import { Icon } from "./icons";
import { localTaiwanVoice } from "./voice-check";
import { FirstRun, OpenAIPanel, useSessionOpenAI } from "./openai-settings";
import { redirectIfLocked } from "./session-error";
import { Trace } from "./trace";
import {
  ApiError,
  asArray,
  asRecord,
  askScene,
  canConfigureOpenAI,
  correctScene,
  createScene,
  deleteScene,
  fetchExample,
  getCapabilities,
  getEvaluationSummary,
  getExamples,
  health,
  hosted,
  readEvidence,
  synthesize,
  transcribe,
  type ExampleInfo,
  type EvaluationSummary,
  type SceneResponse,
  type TeacherInput,
  type TracePoint,
} from "@/lib/api";
import { commonVisibleXDomain, pickImagePoint, projectValueToPixel, suggestedX, visibleRangesLabel } from "@/lib/workbench";

type ExampleItem = ExampleInfo;
type TickDraft = { pixel: string; value: string };
type LineDraft = { display_name: string; color_hex: string; x1: string; y1: string; x2: string; y2: string };
type PickTarget = "plot-left-top" | "plot-right-bottom" | `x-tick-${number}` | `y-tick-${number}` | `line-${number}-point-${number}`;
type EvidenceLayers = { frame: boolean; ticks: boolean; fittedLines: boolean; endpoints: boolean; latestResult: boolean; sensitivity: boolean };
const DEFAULT_LINE_COLORS = ["#2443B8", "#A3352A"];
const EVIDENCE_LAYER_DEFAULTS: EvidenceLayers = { frame: false, ticks: false, fittedLines: true, endpoints: false, latestResult: true, sensitivity: false };

const PICK_TARGETS: { value: PickTarget; label: string }[] = [
  { value: "plot-left-top", label: "圖框左上角" },
  { value: "plot-right-bottom", label: "圖框右下角" },
  ...(["x", "y"] as const).flatMap((axis) => [0, 1, 2].map((index) => ({ value: `${axis}-tick-${index}` as PickTarget, label: `${axis} 軸刻度 ${index + 1} 的位置` }))),
  ...([0, 1] as const).flatMap((line) => [0, 1].map((point) => ({ value: `line-${line}-point-${point}` as PickTarget, label: `線 ${line === 0 ? "A" : "B"} 端點 ${point + 1}` }))),
];

const REASON_LABELS: Record<string, string> = {
  UNSUPPORTED_GRAPH: "圖表類型目前不支援",
  UNREADABLE_TICKS: "座標刻度無法可靠辨識",
  INSUFFICIENT_ANCHORS: "刻度資料不足，無法校準座標軸",
  LOW_IMAGE_CLARITY: "影像不夠清晰，刻度或線條可能無法辨識",
  MULTIPLE_PLOT_FRAMES: "圖片中有多個候選圖框，無法可靠選定座標圖",
  DISCONTINUOUS_SERIES: "線條有中斷，無法確認完整直線",
  OCR_UNAVAILABLE: "本機刻度文字辨識目前不可用",
  NONLINEAR_AXIS: "座標軸不是可確認的線性數值軸",
  UNSUPPORTED_SCALE: "座標軸尺度目前不支援",
  TICK_RESIDUAL: "刻度位置與線性校準不一致",
  LOW_ANCHOR_SPAN: "最外側刻度距離不足，無法可靠校準",
  SERIES_AMBIGUOUS: "兩條線無法可靠區分",
  NONLINEAR_SERIES: "線條不符合直線條件",
  LOW_SPAN: "可用線段範圍不足",
  NO_OVERLAP: "兩條線沒有可共同檢查的圖內範圍",
  OUTSIDE_VISIBLE_DOMAIN: "指定位置超出圖中可見範圍",
  ORIGIN_MISMATCH: "刻度推算的原點與兩軸交叉處不符",
  UNSTABLE_COMPARISON: "兩條線的比較對像素誤差過於敏感",
  OVERLAPPING_COMPARISON: "兩條線的估計範圍重疊，無法可靠排序",
  UNSTABLE_AXIS_INTERCEPT: "與座標軸的交點對像素誤差過於敏感",
  UNSTABLE_READ_Y: "線條或刻度稍微偏移，讀到的 y 就差太多。請換一張較清晰的圖。",
  UNSTABLE_INTERSECTION: "交點對像素誤差過於敏感",
  AMBIGUOUS_INTENT: "問題還缺資訊或有字聽錯，請照提示補充後再送出",
  UNSUPPORTED_QUERY: "問題不在目前支援的圖內問答範圍",
  MISSING_CONTEXT: "尚無可供追問的已確認答案",
  NEEDS_REVIEW: "需要教師核對圖表資料",
  TEACHER_TWO_ANCHORS: "教師僅提供兩個校準點，該軸未做獨立刻度檢查",
  PROVIDER_UNAVAILABLE: "必要的分析服務目前無法使用",
  EXPIRED_SCENE: "場景已逾時，請重新選擇圖表",
  INVALID_INPUT: "輸入資料格式不正確",
  INVALID_PLOT_BOX: "圖框必須位於圖片內，且範圍足夠",
  INVALID_TICK_POSITION: "刻度像素位置必須落在對應的座標軸上",
  INVALID_SERIES_POINTS: "直線端點必須位於圖框內，且 x 位置不同",
};

const RESULT_LABELS: Record<string, string> = {
  answered: "已回答",
  no_visible_intersection: "共同可見範圍內未找到交點",
  uncertain: "結果不確定",
  unsupported: "目前不支援這種問題",
  needs_clarification: "需要再確認問題內容",
  needs_review: "需要教師核對",
  out_of_domain: "超出圖中可見範圍",
  error: "本次分析未完成",
};

function record(value: unknown): Record<string, unknown> {
  return asRecord(value) ?? {};
}

function array(value: unknown): Record<string, unknown>[] {
  return asArray(value).map(record);
}

function text(value: unknown, fallback = "") {
  return typeof value === "string" ? value : fallback;
}

function number(value: unknown): number | undefined {
  return typeof value === "number" && Number.isFinite(value) ? value : undefined;
}

function formatNumeric(value: unknown, maximumFractionDigits = 6): string {
  const numeric = number(value);
  if (numeric === undefined) return "未提供";
  return new Intl.NumberFormat("zh-Hant-TW", { maximumFractionDigits: Math.max(0, Math.min(8, maximumFractionDigits)), signDisplay: "negative" }).format(numeric);
}

function responseScene(value: SceneResponse): Record<string, unknown> {
  return value.scene as unknown as Record<string, unknown>;
}

function axesOf(scene: Record<string, unknown>) {
  const axes = record(scene.axes);
  return { x: record(axes.x), y: record(axes.y) };
}

function rangeLabel(value: unknown, minimumFractionDigits = 0): string {
  if (!Array.isArray(value) || value.length !== 2 || typeof value[0] !== "number" || typeof value[1] !== "number") return "尚未確認";
  const formatter = new Intl.NumberFormat("zh-Hant-TW", { minimumFractionDigits, maximumFractionDigits: 2, signDisplay: "negative" });
  return `${formatter.format(value[0])} 至 ${formatter.format(value[1])}`;
}

function qualityLabel(scene: Record<string, unknown>) {
  const status = text(record(scene.quality).status, "unknown");
  if (status === "ready") return "品質檢查通過";
  if (status === "needs_review") return "需要教師核對";
  if (status === "rejected") return "這張圖目前無法自動解析";
  return "等待解析結果";
}

function describeScene(scene: Record<string, unknown>): string {
  const { x, y } = axesOf(scene);
  const lines = array(scene.series).map((line, index) => {
    const name = text(line.display_name, index === 0 ? "線 A" : "線 B");
    const estimate = record(line.estimate);
    const slope = number(estimate.m);
    const direction = slope === undefined
      ? "走向尚未確認"
      : Math.abs(slope) < 0.000001
        ? "估計走向大致水平"
        : slope > 0
          ? "估計由左至右上升"
          : "估計由左至右下降";
    return `${name}：${direction}。可見 x 範圍 ${visibleRangesLabel(line.visible_x_intervals)}。`;
  });
  return [
    `圖名：${text(scene.title, "未命名圖表")}。`,
    `x 軸 ${text(x.label, "名稱未確認")}，可見範圍 ${rangeLabel(x.domain)}；y 軸 ${text(y.label, "名稱未確認")}，可見範圍 ${rangeLabel(y.domain)}。`,
    ...lines,
    `目前狀態：${qualityLabel(scene)}。`,
  ].join(" ");
}

function apiErrorMessage(error: unknown) {
  if (error instanceof ApiError) {
    if (error.code && REASON_LABELS[error.code]) return `${reasonLabel(error.code)}${error.requestId ? `（請求編號 ${error.requestId}）` : ""}`;
    return `${error.message}${error.requestId ? `（請求編號 ${error.requestId}）` : ""}`;
  }
  if (error instanceof DOMException && error.name === "AbortError") return "請求已取消。";
  return "無法連上分析服務。請確認服務已啟動，再試一次。";
}

function reasonLabel(code: string): string {
  const axisCode = code.match(/^([XY])_(.+)$/);
  const axis = axisCode?.[1] === "X" ? "x 軸" : axisCode?.[1] === "Y" ? "y 軸" : "";
  const base = axisCode?.[2] ?? code;
  const label = REASON_LABELS[base] ?? "目前無法可靠解析這張圖";
  return axis ? `${axis}：${label}` : label;
}

const desktop = process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP === "1";

export default function Workbench() {
  const [examples, setExamples] = useState<ExampleItem[]>([]);
  const [backendReady, setBackendReady] = useState<boolean | undefined>();
  const [capabilities, setCapabilities] = useState<Partial<Awaited<ReturnType<typeof getCapabilities>>>>({});
  const [allowProviderForImage, setAllowProviderForImage] = useState(false);
  const [allowProviderForQuestion, setAllowProviderForQuestion] = useState(false);
  const resetProviderConsent = useCallback(() => {
    setAllowProviderForImage(false);
    setAllowProviderForQuestion(false);
  }, []);
  const openAI = useSessionOpenAI(resetProviderConsent);
  const [started, setStarted] = useState(false);
  const title = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (started) title.current?.focus();
  }, [started]);
  const speechCapability = hosted
    ? capabilities.speech === "openai" ? "openai" : "unavailable"
    : capabilities.speech === "system" ? "system" : "browser";
  const transcriptionCapability = hosted
    ? capabilities.transcription === "openai" ? "openai" : "unavailable"
    : capabilities.transcription === "local_whisper" ? "local_whisper" : "unavailable";
  const sessionAvailable = desktop && capabilities.session_openai === true && canConfigureOpenAI();
  const visionProvider = openAI.active ? openAI.active.remaining > 0 : !openAI.pending && capabilities.vision_provider === true;
  const intentProvider = openAI.active ? openAI.active.remaining > 0 : !openAI.pending && capabilities.intent_provider === true;
  const [scene, setScene] = useState<Record<string, unknown>>();
  const [previewUrl, setPreviewUrl] = useState<string>();
  const [previewName, setPreviewName] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("");
  const [results, setResults] = useState<Record<string, unknown>[]>([]);
  const [expandedEvidence, setExpandedEvidence] = useState(false);
  const [evidenceUrls, setEvidenceUrls] = useState<Record<string, string>>({});
  const [evidenceLayers, setEvidenceLayers] = useState<EvidenceLayers>(EVIDENCE_LAYER_DEFAULTS);
  const [teacherOpen, setTeacherOpen] = useState(false);
  const [teacherPickTarget, setTeacherPickTarget] = useState<PickTarget>("plot-left-top");
  const [teacherPickMessage, setTeacherPickMessage] = useState("");
  const [teacherReason, setTeacherReason] = useState("");
  const [confirmedTeacher, setConfirmedTeacher] = useState(false);
  const [xTicks, setXTicks] = useState<TickDraft[]>([{ pixel: "", value: "" }, { pixel: "", value: "" }, { pixel: "", value: "" }]);
  const [yTicks, setYTicks] = useState<TickDraft[]>([{ pixel: "", value: "" }, { pixel: "", value: "" }, { pixel: "", value: "" }]);
  const [plotBox, setPlotBox] = useState({ left: "", top: "", right: "", bottom: "" });
  const [lines, setLines] = useState<LineDraft[]>([
    { display_name: "線 A", color_hex: DEFAULT_LINE_COLORS[0], x1: "", y1: "", x2: "", y2: "" },
    { display_name: "線 B", color_hex: DEFAULT_LINE_COLORS[1], x1: "", y1: "", x2: "", y2: "" },
  ]);
  const [audioDraft, setAudioDraft] = useState<Blob>();
  const [transcript, setTranscript] = useState<string>();
  const [transcriptHints, setTranscriptHints] = useState<string[]>([]);
  const [transcriptConfirmed, setTranscriptConfirmed] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [audioMessage, setAudioMessage] = useState("");
  const [speakingId, setSpeakingId] = useState("");
  const [audioBusy, setAudioBusy] = useState("");
  const [cursor, setCursor] = useState<TracePoint>();
  const traceControls = useRef<{ stop: () => void }>(null);
  const questionInput = useRef<HTMLTextAreaElement>(null);
  const sceneHeading = useRef<HTMLHeadingElement>(null);
  useEffect(() => {
    if (scene) sceneHeading.current?.focus();
  }, [scene]);
  const [evaluationOpen, setEvaluationOpen] = useState(false);
  const [evaluationSummary, setEvaluationSummary] = useState<EvaluationSummary>();
  const [evaluationLoading, setEvaluationLoading] = useState(false);
  const [evaluationError, setEvaluationError] = useState("");

  const epoch = useRef(0);
  const microphoneRequestId = useRef(0);
  const speechRunId = useRef(0);
  const controllers = useRef(new Map<string, AbortController>());
  const sceneRef = useRef<string | undefined>(undefined);
  const previewRef = useRef<string | undefined>(undefined);
  const evidenceUrlsRef = useRef<Record<string, string>>({});
  const recorderRef = useRef<MediaRecorder | undefined>(undefined);
  const streamRef = useRef<MediaStream | undefined>(undefined);
  const recordTimerRef = useRef<number | undefined>(undefined);
  const playerRef = useRef<HTMLAudioElement | undefined>(undefined);
  const audioUrlRef = useRef<string | undefined>(undefined);
  const graphImageRef = useRef<HTMLImageElement>(null);
  const evaluationControllerRef = useRef<AbortController | undefined>(undefined);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const clearTriggerRef = useRef<HTMLButtonElement>(null);
  const uploadInputRef = useRef<HTMLInputElement>(null);

  const abortAll = useCallback(() => {
    for (const controller of controllers.current.values()) controller.abort();
    controllers.current.clear();
  }, []);

  const beginRequest = useCallback((key: string) => {
    controllers.current.get(key)?.abort();
    const controller = new AbortController();
    controllers.current.set(key, controller);
    return controller;
  }, []);

  const stopAudio = useCallback(() => {
    speechRunId.current += 1;
    traceControls.current?.stop();
    controllers.current.get("speech")?.abort();
    controllers.current.delete("speech");
    playerRef.current?.pause();
    if (playerRef.current) playerRef.current.currentTime = 0;
    playerRef.current = undefined;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = undefined;
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
    setSpeakingId("");
    setAudioBusy(current => current === "playing" ? "" : current);
    setAudioMessage(message => /^(正在朗讀答案|使用此瀏覽器提供的本機)/.test(message) ? "" : message);
  }, []);

  useEffect(() => {
    if (audioBusy !== "playing") return;
    const stop = (event: KeyboardEvent) => { if (event.key === "Escape") stopAudio(); };
    document.addEventListener("keydown", stop);
    return () => document.removeEventListener("keydown", stop);
  }, [audioBusy, stopAudio]);

  const stopRecorder = useCallback((discard: boolean) => {
    window.clearInterval(recordTimerRef.current);
    recordTimerRef.current = undefined;
    const recorder = recorderRef.current;
    if (discard) {
      recorderRef.current = undefined;
      if (recorder) {
        recorder.ondataavailable = null;
        recorder.onstop = null;
      }
      setRecording(false);
      setAudioDraft(undefined);
      setTranscriptConfirmed(false);
    }
    if (recorder && recorder.state !== "inactive") recorder.stop();
    else if (!discard) {
      // A disconnected device may already be inactive. Let a queued final
      // data event finish the draft, but don't leave the stop button stuck.
      setRecording(false);
      setAudioMessage("錄音裝置已停止。若未收到內容，請重新錄音或改用文字。");
    }
    streamRef.current?.getTracks().forEach((track) => track.stop());
    streamRef.current = undefined;
  }, []);

  const resetAudio = useCallback(() => {
    microphoneRequestId.current += 1;
    controllers.current.get("transcription")?.abort();
    if (recorderRef.current || streamRef.current) stopRecorder(true);
    setAudioDraft(undefined);
    setTranscript(undefined);
    setTranscriptHints([]);
    setTranscriptConfirmed(false);
    setAudioMessage("");
    stopAudio();
  }, [stopAudio, stopRecorder]);

  const retireScene = useCallback((id: string | undefined) => {
    if (id) void deleteScene(id).catch(redirectIfLocked);
  }, []);

  useEffect(() => {
    if (window.location.origin === "http://localhost:3216") {
      const demo = new URL(window.location.href);
      demo.hostname = "127.0.0.1";
      window.location.replace(demo.href);
      return;
    }
    // Chrome loads voices lazily; ask early so a failed cloud reading can fall back at once.
    window.speechSynthesis?.getVoices();
    const controller = new AbortController();
    const capabilitiesRequest = getCapabilities(controller.signal).then(caps => {
      if (!controller.signal.aborted) setCapabilities(caps);
    });
    void Promise.all([health(controller.signal), capabilitiesRequest, getExamples(controller.signal)])
      .then(([, , rows]) => {
        setBackendReady(true);
        setExamples(rows);
      })
      .catch((reason: unknown) => {
        if (redirectIfLocked(reason)) return;
        if (!(reason instanceof DOMException && reason.name === "AbortError")) setBackendReady(false);
      });
    return () => {
      controller.abort();
      abortAll();
      evaluationControllerRef.current?.abort();
      evaluationControllerRef.current = undefined;
      microphoneRequestId.current += 1;
      speechRunId.current += 1;
      playerRef.current?.pause();
      playerRef.current = undefined;
      if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
      audioUrlRef.current = undefined;
      if ("speechSynthesis" in window) window.speechSynthesis.cancel();
      window.clearInterval(recordTimerRef.current);
      if (recorderRef.current && recorderRef.current.state !== "inactive") {
        recorderRef.current.ondataavailable = null;
        recorderRef.current.onstop = null;
        recorderRef.current.stop();
      }
      recorderRef.current = undefined;
      streamRef.current?.getTracks().forEach((track) => track.stop());
      if (previewRef.current) URL.revokeObjectURL(previewRef.current);
      for (const url of Object.values(evidenceUrlsRef.current)) URL.revokeObjectURL(url);
      if (sceneRef.current) void deleteScene(sceneRef.current).catch(redirectIfLocked);
    };
    // Initial page lifecycle cleanup only; evidence URL cleanup is handled whenever sources change.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function loadFile(file: File) {
    if (!/^image\/(png|jpeg)$/.test(file.type)) {
      setError("請選擇 PNG 或 JPEG 圖片。SVG、PDF 與其他格式目前不支援。");
      return;
    }
    const currentEpoch = ++epoch.current;
    abortAll();
    stopAudio();
    if (recorderRef.current || streamRef.current) stopRecorder(true);
    retireScene(sceneRef.current);
    sceneRef.current = undefined;
    setScene(undefined);
    setResults([]);
    setQuestion("");
    setExpandedEvidence(false);
    setTeacherOpen(false);
    setTeacherPickMessage("");
    setCursor(undefined);
    setTeacherReason("");
    setConfirmedTeacher(false);
    setEvidenceLayers(EVIDENCE_LAYER_DEFAULTS);
    setAllowProviderForImage(false);
    setAllowProviderForQuestion(false);
    setError("");
    resetAudio();
    for (const url of Object.values(evidenceUrls)) URL.revokeObjectURL(url);
    evidenceUrlsRef.current = {};
    setEvidenceUrls({});
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    const imageUrl = URL.createObjectURL(file);
    previewRef.current = imageUrl;
    setPreviewUrl(imageUrl);
    setPreviewName(file.name);
    setBusy("正在傳送圖表並檢查刻度與線條…");
    const controller = beginRequest("scene");
    try {
      const response = await createScene(file, file.name, controller.signal, allowProviderForImage, openAI.selection);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("scene") !== controller) return;
      const parsed = responseScene(response);
      sceneRef.current = text(parsed.scene_id);
      setScene(parsed);
      setBusy("");
      seedTeacher(parsed);
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (currentEpoch === epoch.current && !(reason instanceof DOMException && reason.name === "AbortError")) {
        setError(apiErrorMessage(reason));
        setBusy("");
      }
    } finally {
      if (controllers.current.get("scene") === controller) controllers.current.delete("scene");
    }
  }

  function seedTeacher(next: Record<string, unknown>) {
    const box = record(next.plot_box_px);
    setPlotBox({ left: inputNum(box.left), top: inputNum(box.top), right: inputNum(box.right), bottom: inputNum(box.bottom) });
    const { x, y } = axesOf(next);
    setXTicks(tickRows(x));
    setYTicks(tickRows(y));
    const rows = array(next.series);
    setLines([0, 1].map((index) => {
      const row = rows[index] ?? {};
      const endpoints = asArray(row.pixel_endpoints).map(record);
      const p1 = endpoints[0] ?? {};
      const p2 = endpoints[1] ?? {};
      return {
        display_name: text(row.display_name, index ? "線 B" : "線 A"),
        color_hex: text(row.color_hex, DEFAULT_LINE_COLORS[index]),
        x1: inputNum(p1.x), y1: inputNum(p1.y), x2: inputNum(p2.x), y2: inputNum(p2.y),
      };
    }));
  }

  function inputNum(value: unknown) {
    return number(value) === undefined ? "" : String(value);
  }

  function tickRows(axis: Record<string, unknown>): TickDraft[] {
    const anchors = array(axis.anchors);
    const checks = array(axis.independent_checks);
    const rows = [...anchors, ...checks].slice(0, 12).map((tick) => ({ pixel: inputNum(tick.pixel), value: inputNum(tick.value) }));
    while (rows.length < 3) rows.push({ pixel: "", value: "" });
    return rows;
  }

  async function chooseExample(item: ExampleItem) {
    const currentEpoch = ++epoch.current;
    abortAll();
    stopAudio();
    if (recorderRef.current || streamRef.current) stopRecorder(true);
    retireScene(sceneRef.current);
    sceneRef.current = undefined;
    setScene(undefined);
    setResults([]);
    setQuestion("");
    setExpandedEvidence(false);
    setTeacherOpen(false);
    setCursor(undefined);
    setTeacherReason("");
    setConfirmedTeacher(false);
    setEvidenceLayers(EVIDENCE_LAYER_DEFAULTS);
    setAllowProviderForImage(false);
    setAllowProviderForQuestion(false);
    setError("");
    resetAudio();
    for (const url of Object.values(evidenceUrls)) URL.revokeObjectURL(url);
    evidenceUrlsRef.current = {};
    setEvidenceUrls({});
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    setBusy(`正在載入「${item.title}」…`);
    const controller = beginRequest("scene");
    try {
      const image = await fetchExample(item.id, controller.signal);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("scene") !== controller) return;
      const url = URL.createObjectURL(image);
      previewRef.current = url;
      setPreviewUrl(url);
      setPreviewName(item.title);
      setBusy("已取得範例圖片，正在辨識圖框、刻度與直線…");
      const response = await createScene(image, `${item.title}.png`, controller.signal, allowProviderForImage, openAI.selection);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("scene") !== controller) return;
      const parsed = responseScene(response);
      sceneRef.current = text(parsed.scene_id);
      setScene(parsed);
      setBusy("");
      seedTeacher(parsed);
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (currentEpoch === epoch.current && !(reason instanceof DOMException && reason.name === "AbortError")) {
        setError(apiErrorMessage(reason));
        setBusy("");
      }
    } finally {
      if (controllers.current.get("scene") === controller) controllers.current.delete("scene");
    }
  }

  function onFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (file) void loadFile(file);
  }

  async function requestQuestion(prompt: string) {
    if (!scene || !prompt.trim()) return undefined;
    stopAudio();
    setCursor(undefined);
    setError("");
    setAllowProviderForQuestion(false);
    setBusy("正在根據已檢查的圖表資料計算…");
    const currentEpoch = epoch.current;
    const controller = beginRequest("question");
    try {
      const previousId = text(results.at(-1)?.result_id) || undefined;
      const answer = record(await askScene(text(scene.scene_id), prompt.trim(), previousId, controller.signal, allowProviderForQuestion, openAI.selection));
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("question") !== controller) return undefined;
      setResults((items) => [...items.slice(-29), { ...answer, question_text: prompt.trim() }]);
      setQuestion(draft => draft.trim() === prompt.trim() ? "" : draft);
      setBusy("");
      return answer;
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (currentEpoch === epoch.current && controllers.current.get("question") === controller) {
        if (!(reason instanceof DOMException && reason.name === "AbortError")) setError(apiErrorMessage(reason));
        setBusy("");
      }
      return undefined;
    } finally {
      if (controllers.current.get("question") === controller) controllers.current.delete("question");
    }
  }

  function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!busy && question.trim()) {
      questionInput.current?.focus({ preventScroll: true });
      void requestQuestion(question);
    }
  }

  function fillQuestion(prompt: string) {
    setQuestion(prompt);
    questionInput.current?.focus();
  }

  async function loadEvaluationPanel() {
    if (evaluationSummary || evaluationControllerRef.current) return;
    setEvaluationLoading(true);
    setEvaluationError("");
    const controller = new AbortController();
    evaluationControllerRef.current = controller;
    try {
      const summary = await getEvaluationSummary(controller.signal);
      if (!controller.signal.aborted && evaluationControllerRef.current === controller) setEvaluationSummary(summary);
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (!controller.signal.aborted && evaluationControllerRef.current === controller) setEvaluationError(apiErrorMessage(reason));
    } finally {
      if (evaluationControllerRef.current === controller) {
        evaluationControllerRef.current = undefined;
        setEvaluationLoading(false);
      }
    }
  }

  async function toggleEvaluationPanel() {
    if (evaluationOpen) {
      setEvaluationOpen(false);
      return;
    }
    setEvaluationOpen(true);
    await loadEvaluationPanel();
  }

  async function submitTeacher(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!scene || !confirmedTeacher) return;
    controllers.current.get("question")?.abort();
    controllers.current.delete("question");
    stopAudio();
    setCursor(undefined);
    // A fully blank optional row is different from a half-entered tick.
    const filled = (rows: TickDraft[]) => rows.filter(t => t.pixel.trim() || t.value.trim());
    const payload: TeacherInput = {
      plot_box_px: {
        left: Number(plotBox.left), top: Number(plotBox.top),
        right: Number(plotBox.right), bottom: Number(plotBox.bottom),
      },
      x_ticks: filled(xTicks).map((tick) => ({ pixel: Number(tick.pixel), value: Number(tick.value) })),
      y_ticks: filled(yTicks).map((tick) => ({ pixel: Number(tick.pixel), value: Number(tick.value) })),
      series: lines.map((line) => ({
        display_name: line.display_name.trim(),
        color_hex: line.color_hex,
        points: [{ x: Number(line.x1), y: Number(line.y1) }, { x: Number(line.x2), y: Number(line.y2) }],
      })) as TeacherInput["series"],
      reason: teacherReason.trim(),
      confirmed: true,
    };
    const hasAllDraftValues = Object.values(plotBox).every((value) => value.trim() !== "")
      && [filled(xTicks), filled(yTicks)].every((ticks) => ticks.length >= 2 && ticks.every((tick) => tick.pixel.trim() !== "" && tick.value.trim() !== ""))
      && lines.every((line) => [line.display_name, line.x1, line.y1, line.x2, line.y2].every((value) => value.trim() !== ""));
    if (!hasAllDraftValues || !teacherPayloadComplete(payload)) {
      setError("請補齊圖框、至少兩個座標刻度、兩條線的端點與核對原因；座標以原圖像素填寫。");
      return;
    }
    setError("");
    setBusy("正在送出教師核對並重新驗證…");
    const currentEpoch = epoch.current;
    const controller = beginRequest("teacher");
    try {
      const next = await correctScene(text(scene.scene_id), payload, controller.signal);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("teacher") !== controller) return;
      const parsed = responseScene(next);
      sceneRef.current = text(parsed.scene_id);
      setScene(parsed);
      setResults([]);
      setCursor(undefined);
      setQuestion("");
      resetAudio();
      for (const url of Object.values(evidenceUrlsRef.current)) URL.revokeObjectURL(url);
      evidenceUrlsRef.current = {};
      setEvidenceUrls({});
      setTeacherOpen(false);
      setConfirmedTeacher(false);
      setTeacherReason("");
      seedTeacher(parsed);
      setBusy("");
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (currentEpoch === epoch.current && controllers.current.get("teacher") === controller) {
        if (!(reason instanceof DOMException && reason.name === "AbortError")) setError(apiErrorMessage(reason));
        setBusy("");
      }
    } finally {
      if (controllers.current.get("teacher") === controller) controllers.current.delete("teacher");
    }
  }

  function teacherPayloadComplete(payload: {
    plot_box_px: Record<string, number>; x_ticks: { pixel: number; value: number }[]; y_ticks: { pixel: number; value: number }[];
    series: { display_name: string; points: { x: number; y: number }[] }[]; reason: string;
  }) {
    const box = payload.plot_box_px;
    const validBox = Object.values(box).every(Number.isFinite) && box.left < box.right && box.top < box.bottom;
    const validTicks = [payload.x_ticks, payload.y_ticks].every((ticks) => ticks.length >= 2 && ticks.every((tick) => Number.isFinite(Number(tick.pixel)) && Number.isFinite(Number(tick.value))));
    const validLines = payload.series.length === 2 && payload.series.every((line) => line.display_name.length > 0 && line.points.every((point) => Number.isFinite(point.x) && Number.isFinite(point.y)) && line.points[0].x !== line.points[1].x);
    return validBox && validTicks && validLines && payload.reason.length >= 3;
  }

  async function startRecording() {
    setAudioMessage("");
    stopAudio();
    const currentEpoch = epoch.current;
    const requestId = ++microphoneRequestId.current;
    setAudioBusy("requesting-microphone");
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === "undefined") {
      setAudioBusy("");
      setAudioMessage("此瀏覽器不支援錄音；可直接在文字欄輸入問題。");
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (currentEpoch !== epoch.current || requestId !== microphoneRequestId.current) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      streamRef.current = stream;
      const preferred = ["audio/webm;codecs=opus", "audio/webm", "audio/mp4"].find((type) => MediaRecorder.isTypeSupported(type));
      const recorder = new MediaRecorder(stream, preferred ? { mimeType: preferred } : undefined);
      // Keep each recording's data and consent separate, even if stop events arrive late.
      const chunks: Blob[] = [];
      recorderRef.current = recorder;
      recorder.ondataavailable = (event) => { if (event.data.size) chunks.push(event.data); };
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        if (recorderRef.current !== recorder || currentEpoch !== epoch.current) return;
        window.clearInterval(recordTimerRef.current);
        streamRef.current = undefined;
        recorderRef.current = undefined;
        setRecording(false);
        const blob = new Blob(chunks, { type: recorder.mimeType || "audio/webm" });
        if (blob.size) {
          setAudioDraft(blob);
          setAudioMessage("錄音已停止，可轉成文字或丟棄錄音。");
        } else setAudioMessage("沒有收到錄音內容，請再試一次或改用文字輸入。");
      };
      recorder.start();
      setTranscript(undefined);
      setTranscriptHints([]);
      setAudioDraft(undefined);
      setTranscriptConfirmed(false);
      setRecording(true);
      setRecordSeconds(0);
      const started = performance.now();
      recordTimerRef.current = window.setInterval(() => {
        const seconds = Math.round((performance.now() - started) / 1000);
        setRecordSeconds(Math.min(seconds, 30));
        if (seconds >= 30) stopRecorder(false);
      }, 1000);
      setAudioBusy("");
      setAudioMessage("正在錄音，最長 30 秒。停止後可確認是否送出逐字稿轉換。");
    } catch {
      if (currentEpoch === epoch.current && requestId === microphoneRequestId.current) {
        setAudioBusy("");
        recorderRef.current = undefined;
        streamRef.current?.getTracks().forEach(track => track.stop());
        streamRef.current = undefined;
        setAudioMessage("無法開始錄音，請檢查麥克風權限或改用文字輸入。");
      }
    }
  }

  function cancelRecording() {
    microphoneRequestId.current += 1;
    controllers.current.get("transcription")?.abort();
    setAudioBusy("");
    stopRecorder(true);
    setRecordSeconds(0);
    setAudioDraft(undefined);
    setTranscriptConfirmed(false);
    setAudioMessage("錄音已取消，內容已清除。");
  }

  async function sendRecording() {
    if (!audioDraft || (!hosted && !transcriptConfirmed)) return;
    setAudioBusy("transcribing");
    setAudioMessage("正在送出已確認的錄音轉寫請求…");
    const controller = beginRequest("transcription");
    const currentEpoch = epoch.current;
    try {
      const transcriptResponse = record(await transcribe(audioDraft, `question.${audioDraft.type.includes("mp4") ? "mp4" : "webm"}`, controller.signal, array(scene?.series).map((line) => text(line.display_name)).filter(Boolean)));
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("transcription") !== controller) return;
      setTranscript(text(transcriptResponse.text));
      setTranscriptHints(asArray(transcriptResponse.confirmation_hints).filter((hint): hint is string => typeof hint === "string"));
      setAudioMessage("逐字稿已產生，請確認負號、小數與線名，再填入問題欄送出。");
      setAudioDraft(undefined);
      setTranscriptConfirmed(false);
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (currentEpoch === epoch.current && controllers.current.get("transcription") === controller && !(reason instanceof DOMException && reason.name === "AbortError")) setAudioMessage(apiErrorMessage(reason));
    } finally {
      if (currentEpoch === epoch.current && controllers.current.get("transcription") === controller) setAudioBusy("");
      if (controllers.current.get("transcription") === controller) controllers.current.delete("transcription");
    }
  }

  function useTranscript() {
    if (!transcript?.trim()) return;
    fillQuestion(transcript);
    setAudioMessage("逐字稿已帶入問題欄；請檢查後再按「送出問題」。");
  }

  async function playResult(result: Record<string, unknown>) {
    stopAudio();
    const playId = speechRunId.current;
    const currentEpoch = epoch.current;
    const speechText = text(result.speech_text, text(result.display_text));
    if (!speechText) return;
    setSpeakingId(text(result.result_id));
    setAudioBusy("playing");
    if ((speechCapability === "system" || speechCapability === "openai") && scene && text(result.result_id)) {
      const controller = beginRequest("speech");
      try {
        const blob = await synthesize(text(scene.scene_id), text(result.result_id), controller.signal, hosted);
        if (controller.signal.aborted || playId !== speechRunId.current || currentEpoch !== epoch.current) return;
        const url = URL.createObjectURL(blob);
        audioUrlRef.current = url;
        const audio = new Audio(url);
        playerRef.current = audio;
        audio.onended = () => { if (playId === speechRunId.current) stopAudio(); };
        audio.onerror = () => {
          if (!controller.signal.aborted && playId === speechRunId.current && currentEpoch === epoch.current) fallbackSpeech(speechText, text(result.result_id));
        };
        await audio.play();
        if (controller.signal.aborted || playId !== speechRunId.current || currentEpoch !== epoch.current) return;
        setAudioBusy("playing");
        setAudioMessage("正在朗讀答案，按 Esc 可停止。");
        return;
      } catch (reason) {
        if (redirectIfLocked(reason)) return;
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        if (playId !== speechRunId.current || currentEpoch !== epoch.current || controller.signal.aborted) return;
        if (!hosted) setAudioMessage("本機服務暫時無法播放，改用瀏覽器朗讀。文字會留在裝置上。");
      } finally {
        if (controllers.current.get("speech") === controller) controllers.current.delete("speech");
      }
    }
    fallbackSpeech(speechText, text(result.result_id));
  }

  function fallbackSpeech(value: string, id: string) {
    stopAudio();
    if (!("speechSynthesis" in window)) {
      setAudioBusy("");
      setAudioMessage("此瀏覽器沒有可用的語音合成；答案文字仍可閱讀。");
      return;
    }
    const localVoice = localTaiwanVoice();
    if (!localVoice) {
      setAudioBusy("");
      setAudioMessage("找不到可確認為本機的繁體中文語音；答案文字仍可閱讀，也可使用螢幕閱讀器。");
      return;
    }
    const utterance = new SpeechSynthesisUtterance(value);
    const utteranceRunId = speechRunId.current;
    utterance.voice = localVoice;
    utterance.lang = localVoice.lang;
    utterance.onend = () => { if (utteranceRunId === speechRunId.current) stopAudio(); };
    utterance.onerror = () => {
      if (utteranceRunId !== speechRunId.current) return;
      setAudioBusy("");
      setAudioMessage("瀏覽器語音播放失敗；答案文字仍可閱讀。");
    };
    setAudioMessage("使用此瀏覽器提供的本機繁體中文語音。若語音不合適，可停止並閱讀頁面文字。");
    setAudioBusy("playing");
    setSpeakingId(id);
    window.speechSynthesis.speak(utterance);
  }

  async function toggleEvidence(item: Record<string, unknown>) {
    const evidenceId = text(item.id);
    const artifactId = text(item.artifact_id);
    if (!evidenceId || !artifactId || !scene) return;
    if (evidenceUrls[evidenceId]) {
      URL.revokeObjectURL(evidenceUrls[evidenceId]);
      setEvidenceUrls((urls) => { const next = { ...urls }; delete next[evidenceId]; evidenceUrlsRef.current = next; return next; });
      return;
    }
    const controller = beginRequest(`evidence-${evidenceId}`);
    const currentEpoch = epoch.current;
    try {
      const blob = await readEvidence(text(scene.scene_id), artifactId, controller.signal);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get(`evidence-${evidenceId}`) !== controller) return;
      const url = URL.createObjectURL(blob);
      setEvidenceUrls((urls) => { const next = { ...urls, [evidenceId]: url }; evidenceUrlsRef.current = next; return next; });
    } catch (reason) {
      if (redirectIfLocked(reason)) return;
      if (currentEpoch === epoch.current && controllers.current.get(`evidence-${evidenceId}`) === controller && !(reason instanceof DOMException && reason.name === "AbortError")) setError(apiErrorMessage(reason));
    } finally {
      if (controllers.current.get(`evidence-${evidenceId}`) === controller) controllers.current.delete(`evidence-${evidenceId}`);
    }
  }

  async function clearScene() {
    void openAI.clear();
    const id = sceneRef.current;
    epoch.current += 1;
    abortAll();
    microphoneRequestId.current += 1;
    stopAudio();
    if (recorderRef.current || streamRef.current) stopRecorder(true);
    setBusy("");
    closeClearDialog(false);
    sceneRef.current = undefined;
    setScene(undefined);
    setResults([]);
    setQuestion("");
    setPreviewName("");
    setBusy("");
    setTeacherOpen(false);
    setTeacherPickMessage("");
    setCursor(undefined);
    setTeacherReason("");
    setConfirmedTeacher(false);
    setEvidenceLayers(EVIDENCE_LAYER_DEFAULTS);
    setAllowProviderForImage(false);
    setAllowProviderForQuestion(false);
    for (const url of Object.values(evidenceUrls)) URL.revokeObjectURL(url);
    evidenceUrlsRef.current = {};
    setEvidenceUrls({});
    if (previewRef.current) URL.revokeObjectURL(previewRef.current);
    previewRef.current = undefined;
    setPreviewUrl(undefined);
    resetAudio();
    window.requestAnimationFrame(() => uploadInputRef.current?.focus());
    setError("");
    if (id) {
      const controller = beginRequest("delete");
      const timeout = AbortSignal.timeout(5000);
      try {
        await deleteScene(id, AbortSignal.any([controller.signal, timeout]));
      } catch (reason) {
        if (redirectIfLocked(reason)) return;
        // 網頁版伺服器不保存圖表，資料只在本分頁的簽章內，清除本頁即已完成。
        if (!hosted) setError("本頁的圖表、問答與語音已清除。無法確認分析服務是否也已刪除暫存，暫存可能會在保存時間到期後自動清除。");
      } finally {
        if (controllers.current.get("delete") === controller) controllers.current.delete("delete");
      }
    }
  }

  function openClearDialog() {
    dialogRef.current?.showModal();
  }

  function closeClearDialog(returnFocus = true) {
    dialogRef.current?.close();
    if (returnFocus) window.requestAnimationFrame(() => clearTriggerRef.current?.focus());
  }

  function updateTick(axis: "x" | "y", index: number, key: keyof TickDraft, value: string) {
    const setter = axis === "x" ? setXTicks : setYTicks;
    setter((rows) => rows.map((row, rowIndex) => rowIndex === index ? { ...row, [key]: value } : row));
  }

  function updateLine(index: number, key: keyof LineDraft, value: string) {
    setLines((rows) => rows.map((row, rowIndex) => rowIndex === index ? { ...row, [key]: value } : row));
  }

  function handleGraphPick(event: React.MouseEvent<HTMLButtonElement>) {
    const image = graphImageRef.current;
    if (!teacherOpen || !image || !image.naturalWidth || !image.naturalHeight) return;
    const bounds = image.getBoundingClientRect();
    if (event.detail === 0) {
      const focusTarget = teacherPickTarget === "plot-left-top" ? "teacher-box-left"
        : teacherPickTarget === "plot-right-bottom" ? "teacher-box-right"
          : teacherPickTarget.startsWith("x-tick-") ? `x-pixel-${teacherPickTarget.slice(-1)}`
            : teacherPickTarget.startsWith("y-tick-") ? `y-pixel-${teacherPickTarget.slice(-1)}`
              : `teacher-${teacherPickTarget}`;
      document.getElementById(focusTarget)?.focus();
      return;
    }
    const clickX = event.clientX;
    const clickY = event.clientY;
    const point = pickImagePoint(clickX, clickY, bounds, image.naturalWidth, image.naturalHeight);
    if (!point) return;
    const savedPoint = teacherPickTarget.startsWith("plot-") ? { x: Math.round(point.x), y: Math.round(point.y) } : point;
    const targetIndex = PICK_TARGETS.findIndex((target) => target.value === teacherPickTarget);
    const nextTarget = PICK_TARGETS[Math.min(targetIndex + 1, PICK_TARGETS.length - 1)];
    if (teacherPickTarget === "plot-left-top") setPlotBox((box) => ({ ...box, left: String(savedPoint.x), top: String(savedPoint.y) }));
    else if (teacherPickTarget === "plot-right-bottom") setPlotBox((box) => ({ ...box, right: String(savedPoint.x), bottom: String(savedPoint.y) }));
    else {
      const tickMatch = teacherPickTarget.match(/^([xy])-tick-(\d)$/);
      const lineMatch = teacherPickTarget.match(/^line-(\d)-point-(\d)$/);
      if (tickMatch) {
        const axis = tickMatch[1] as "x" | "y";
        const rowIndex = Number(tickMatch[2]);
        (axis === "x" ? setXTicks : setYTicks)((rows) => rows.map((row, index) => index === rowIndex ? { ...row, pixel: String(axis === "x" ? savedPoint.x : savedPoint.y) } : row));
      } else if (lineMatch) {
        const lineIndex = Number(lineMatch[1]);
        const pointIndex = Number(lineMatch[2]);
        setLines((rows) => rows.map((line, index) => index === lineIndex
          ? { ...line, [pointIndex === 0 ? "x1" : "x2"]: String(savedPoint.x), [pointIndex === 0 ? "y1" : "y2"]: String(savedPoint.y) }
          : line));
      }
    }
    const finished = targetIndex === PICK_TARGETS.length - 1;
    setTeacherPickMessage(`${PICK_TARGETS[targetIndex].label} 已標記。${finished ? "請回表單核對刻度數值和位置。" : "接著點選 " + nextTarget.label + "。"}`);
    setTeacherPickTarget(nextTarget.value);
  }

  function openTeacherPicker() {
    seedTeacher(scene ?? {});
    setTeacherPickTarget("plot-left-top");
    setTeacherPickMessage("選擇要標定的欄位，再點選原圖；也可以直接編輯下方像素欄位。");
    setTeacherOpen((open) => !open);
    if (!teacherOpen) {
      stopAudio();
      setCursor(undefined);
      window.requestAnimationFrame(() => document.getElementById("teacher-title")?.focus());
    }
    setError("");
  }

  const imageWidth = number(record(scene?.image_size).width) || 880;
  const imageHeight = number(record(scene?.image_size).height) || 722;
  const quality = scene ? record(scene.quality) : undefined;
  const reasons = quality ? asArray(quality.reason_codes).filter((reason): reason is string => typeof reason === "string") : [];
  const evidence = scene ? array(scene.evidence) : [];
  const sceneSeries = scene ? array(scene.series) : [];
  const ready = quality?.status === "ready";
  const explorationDomain = ready ? commonVisibleXDomain(sceneSeries) : undefined;
  const sampleX = explorationDomain && suggestedX(explorationDomain);
  const lineNames = sceneSeries.map(line => text(line.display_name));
  const line = lineNames[0];
  const latest = results.at(-1);
  const followUp = latest?.status === "answered" && record(latest.intent).intent === "read_y";
  const mediaBlocked = recording || audioBusy === "requesting-microphone" || audioBusy === "transcribing";
  const prompts = [
    ...(followUp ? ["另一條呢？"] : []),
    "兩條線在哪裡相交？",
    ...(sampleX ? [`x = ${sampleX} 時，${line} 的 y 是多少？`, `x = ${sampleX} 時，哪條線比較高？差多少？`] : []),
    "哪條線比較陡？",
    ...(explorationDomain && explorationDomain[0] < 0 && explorationDomain[1] > 0 ? [`${line} 與 y 軸的交點在哪裡？`] : []),
    "請概述這張圖。",
  ];

  function renderAnswer(result: Record<string, unknown>) {
    if (!scene) return null;
    return <AnswerCard key={text(result.result_id)} result={result} scene={scene} speechCapability={speechCapability} onPlay={() => void playResult(result)} onStop={stopAudio} blocked={mediaBlocked} playing={audioBusy === "playing" && speakingId === result.result_id} />;
  }

  if (process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP === "1" && backendReady === undefined) {
    return <main role="status">檢查服務中…</main>;
  }
  if (sessionAvailable && !started) {
    return <FirstRun platform={capabilities.platform} settings={openAI} onStart={() => setStarted(true)} />;
  }

  return (
    <>
      <a className="skip-link" href="#main-content">跳到主要內容</a>
      <header className="topbar" id="top">
        <div className="brand-lockup">
          <a className="brand" href="#top" aria-label="GraphVoice 數理圖表語音助手"><span className="brand-mark"><Icon name="chart" /></span>GraphVoice</a>
          <small>數理圖表語音助手</small>
        </div>
        <div className={`service-state ${backendReady === true ? "is-online" : backendReady === false ? "is-offline" : ""}`} role="status">
          <Icon name={backendReady === true ? "check" : backendReady === false ? "warning" : "info"} />
          {backendReady === true ? "服務已連線" : backendReady === false ? "服務未連線" : "檢查服務中"}
        </div>
      </header>

      <main id="main-content" className="workspace" tabIndex={-1}>
        <h1 id="page-title" ref={title} tabIndex={-1} className={scene ? "visually-hidden" : "work-title"}>聽見走勢，<span>問出交點</span></h1>
        {sessionAvailable && <OpenAIPanel settings={openAI} />}

        {!scene && (
          <section className="intake-card touch-entry" aria-labelledby="touch-title">
            <div>
              <h2 id="touch-title">用手摸圖，自己找到交點</h2>
              <p>把圖印成凸線圖，讓鏡頭看著手指。摸偏了會換一種方式提示，不會先說答案。</p>
            </div>
            <Link className="primary-button" href="/touch">開始摸圖練習<Icon name="right" /></Link>
          </section>
        )}

        {!scene && (
          <section className="intake-card" aria-labelledby="choose-title">
            <div className="intake-main">
              <div className="intake-content">
                <h2 id="choose-title">選擇一張座標圖</h2>
                <p>選擇 PNG 或 JPEG 圖片，需有兩條不同色直線，每軸至少三個清楚刻度。</p>
                <label className="upload-button">
                  <input ref={uploadInputRef} type="file" accept="image/png,image/jpeg" onChange={onFileChange} aria-describedby="file-guidance" />
                  <Icon name="upload" />從裝置選擇圖片
                </label>
                <p id="file-guidance" className="microcopy">圖片會送至分析服務。請勿上傳個人資料或敏感教材。</p>
                {desktop && visionProvider && <label className="provider-consent"><input type="checkbox" checked={allowProviderForImage} onChange={(event) => setAllowProviderForImage(event.target.checked)} /><span>{openAI.active ? "我同意將下一張圖片（含範例）送交 OpenAI 比對刻度，可能收費。" : "我同意將這張圖片傳給管理者設定的外部視覺服務。請先向管理者確認來源、條款與費用。"}</span></label>}
              </div>
            </div>
            <div className="example-strip" id="examples">
              <h3 className="example-label">或選範例圖</h3><p>每張範例都會重新讀取刻度與線條。</p>
              <div className="example-list" aria-label="可用圖表範例">
                {examples.length ? examples.map((item) => <button key={item.id} className="example-button" onClick={() => void chooseExample(item)} disabled={Boolean(busy)}>{item.title}<Icon name="right" /></button>) : <span className="microcopy">{backendReady === false ? "連線後會載入可用範例。" : "載入範例中…"}</span>}
              </div>
              <p className="microcopy practice-link">想自己出題？<a href="/practice.html" target="_blank" rel="noopener">開啟出題頁（新分頁）</a>，選兩個截距並下載座標圖，再回到這裡上傳。</p>
            </div>
          </section>
        )}

        {busy && <div className="progress-banner" role="status" aria-live="polite"><span className="progress-mark" aria-hidden="true" />{busy}</div>}
        {error && <div className="error-banner" role="alert"><strong>目前無法完成</strong><p>{error}</p><button type="button" className="text-button" onClick={() => setError("")}><Icon name="close" />關閉訊息</button></div>}

        {(scene || previewUrl) && (
          <section className="scene-card" id={scene ? "workflow" : undefined} aria-labelledby="scene-title">
            <div className="scene-heading">
              <div className="scene-title-group">
                <h2 id="scene-title" tabIndex={-1} ref={sceneHeading} aria-describedby={reasons.length ? "scene-info scene-reasons" : "scene-info"}>{previewName}</h2>
                <button ref={clearTriggerRef} className="quiet-button" type="button" onClick={openClearDialog} aria-label="換一張圖，清除圖表與相關資料">換一張圖</button>
              </div>
              <div className="scene-tags" id="scene-info">
                  <span className={`status-tag ${text(quality?.status)}`}><Icon name={quality?.status === "ready" ? "check" : scene ? "warning" : "info"} />{scene ? qualityLabel(scene) : "等待解析"}</span>
                  {scene && <span className="mode-tag">{text(scene.input_mode) === "teacher_prepared" ? "教師核對模式" : "自動解析模式"}</span>}
              </div>
              <div className="scene-actions">
                {ready && <a className="primary-button" href="#question-input">直接提問<Icon name="right" /></a>}
                {explorationDomain && <a className="quiet-button" href="#exploration-title">前往聽圖</a>}
              </div>
            </div>

            <div className={ready ? "scene-content study-grid" : "scene-content"}>
              {scene && <ReadSteps scene={scene} />}
              <div className="image-pane">
                {teacherOpen && <div className="pick-guide" id="marking">
                  <label htmlFor="teacher-pick-target">目前標定目標</label>
                  <select id="teacher-pick-target" value={teacherPickTarget} onChange={event => {
                    setTeacherPickTarget(event.target.value as PickTarget);
                    setTeacherPickMessage("請在圖上點選指定位置。");
                  }}>
                    {PICK_TARGETS.map(target => <option key={target.value} value={target.value}>{target.label}</option>)}
                  </select>
                  <a href="#teacher-title">回核對表單</a>
                  <p className="pick-status" role="status">{teacherPickMessage}</p>
                </div>}
                {previewUrl && <div className="graph-frame"><div className="graph-media" style={{ maxWidth: 680 * imageWidth / imageHeight }}><Image ref={graphImageRef} src={previewUrl} alt="使用者選擇的座標圖原圖；解析框與證據標示可在下方展開查看。" width={imageWidth} height={imageHeight} unoptimized />{scene && <Overlay scene={scene} layers={evidenceLayers} latestResult={cursor ?? latest} teacherOpen={teacherOpen} plotBox={plotBox} xTicks={xTicks} yTicks={yTicks} lines={lines} />}{teacherOpen && <button type="button" className="graph-pick-surface" onClick={handleGraphPick} aria-label={`在原圖點選以標定${PICK_TARGETS.find((target) => target.value === teacherPickTarget)?.label ?? "位置"}`}><span className="visually-hidden">點選圖片標定目前選取的位置</span></button>}</div></div>}
                <p className="image-caption"><span>{previewName}</span>{scene && number(record(scene.image_size).width) ? <span className="tabular-nums">{`${record(scene.image_size).width} × ${record(scene.image_size).height} 像素`}</span> : null}</p>
                {scene && <details className="axis-detail"><summary>調整圖表證據圖層</summary><fieldset className="evidence-layer-controls"><legend>圖表證據圖層</legend>{([["frame", "圖框"], ["ticks", "刻度辨識框"], ["fittedLines", "擬合直線"], ["endpoints", "線名與端點"], ["latestResult", "最新答案位置"], ["sensitivity", "敏感度範圍"]] as const).map(([key, label]) => <label key={key}><input type="checkbox" checked={evidenceLayers[key]} onChange={(event) => setEvidenceLayers((layers) => ({ ...layers, [key]: event.target.checked }))} />{label}</label>)}</fieldset></details>}

              </div>
            {scene && reasons.length > 0 && <div className={`reason-list ${quality?.status === "rejected" ? "reason-error" : ""}`} role="group" aria-label="解析限制">
              <strong className="icon-label"><Icon name="warning" />需要留意</strong>
              <div id="scene-reasons">{reasons.map((reason) => <p key={reason}>{reasonLabel(reason)}</p>)}</div>
            </div>}

            {scene && ready && (
              <div className="question-area">
                <section aria-labelledby="question-title">
                  <h2 id="question-title">你想知道什麼？</h2>
                  <form className="question-form" onSubmit={(event) => void submitQuestion(event)}>
                    <label htmlFor="question-input">輸入問題</label>
                    <div className="question-entry"><textarea id="question-input" ref={questionInput}
                      onKeyDown={event => {
                        if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing && event.keyCode !== 229) {
                          event.preventDefault();
                          event.currentTarget.form?.requestSubmit();
                        }
                      }}
                      value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={280} rows={2} placeholder={sampleX ? `例如：x=${sampleX} 時，${line} 的 y？` : "例如：兩條線在哪裡相交？"} aria-describedby="question-help" /><button className="primary-button" type="submit" disabled={Boolean(busy) || !question.trim()}><Icon name="right" />送出問題</button></div>
                    <p id="question-help" className="microcopy">用自己的話提問，按 Enter 送出，Shift＋Enter 換行。</p>
                    {desktop && intentProvider && <label className="provider-consent question-provider-consent"><input type="checkbox" checked={allowProviderForQuestion} onChange={(event) => setAllowProviderForQuestion(event.target.checked)} /><span>{openAI.active ? "我同意必要時將本題文字、線名與代號、可查項目、圖表識別碼和是否有前題送交 OpenAI，可能收費。" : "我同意本次問題文字提供給管理者已設定的外部意圖服務。未勾選時由本機規則處理。"}</span></label>}
                  </form>

                  {hosted && (speechCapability === "openai" || transcriptionCapability === "openai") &&
                    <p className="voice-notice">錄音會送到 OpenAI 轉成文字，較口語或有錯字的問題會請 OpenAI 判讀意思，朗讀時也會將答案送到 OpenAI 合成語音。</p>}
                  <AudioTools recording={recording} recordSeconds={recordSeconds} audioDraft={audioDraft} transcript={transcript} transcriptHints={transcriptHints} transcriptConfirmed={transcriptConfirmed} audioMessage={audioMessage} audioBusy={audioBusy} transcriptionCapability={transcriptionCapability} onStart={() => void startRecording()} onStop={() => stopRecorder(false)} onCancel={cancelRecording} onConfirm={(checked) => setTranscriptConfirmed(checked)} onSend={() => void sendRecording()} onTranscript={setTranscript} onUseTranscript={useTranscript} />

                  <h3 className="example-label">範例問題 · 選取後可修改</h3>
                  <div className="suggestions" aria-label="問題範例">
                    {prompts.map(prompt => <button key={prompt} type="button" className="suggestion" onClick={() => fillQuestion(prompt)} disabled={Boolean(busy)} aria-label={prompt}>{prompt.replace(/。$/, "")}</button>)}
                  </div>
                </section>
                <div role="status" aria-atomic="true" className="visually-hidden">
                  {latest && <span key={text(latest.result_id)}>{text(latest.display_text)}</span>}
                </div>
                {latest && <section className="answer-list" aria-labelledby="answer-title">
                  <h2 id="answer-title">回答記錄</h2>
                  {results.length > 1 && <details className="previous-answers" key={`past-${text(latest.result_id)}`}>
                    <summary>先前的問答（{results.length - 1} 則）</summary>
                    {results.slice(0, -1).map(result => renderAnswer(result))}
                  </details>}
                  {renderAnswer(latest)}
                </section>}
                {explorationDomain && <Trace
                  key={text(scene.scene_id)} sceneId={text(scene.scene_id)} lines={lineNames}
                  bounds={asArray(axesOf(scene).y.domain).map(Number)}
                  controls={traceControls} onListen={stopAudio} onPosition={setCursor}
                  blocked={mediaBlocked || Boolean(busy)}
                />}
              </div>
            )}
            </div>

          </section>
        )}

        <details className="advanced" onToggle={event => { if (!event.currentTarget.open) setTeacherOpen(false); }}>
          <summary>教師與研究</summary>
          {scene && <button type="button" className="teacher-link" aria-expanded={teacherOpen} aria-controls={teacherOpen ? "teacher-panel" : undefined} onClick={openTeacherPicker}>
            <span className="icon-label"><Icon name="right" /><strong>{teacherOpen ? "收合教師核對" : "開啟教師核對模式"}</strong></span>
            <small>需由教師確認圖框、刻度與直線端點</small>
          </button>}
            {teacherOpen && scene && (
              <section className="teacher-panel" id="teacher-panel" aria-labelledby="teacher-title">
                <div className="subsection-heading"><div><p className="eyebrow"><Icon name="ruler" />教師備援</p><h3 id="teacher-title" tabIndex={-1}>核對圖框、刻度與線段</h3></div><button type="button" className="quiet-button" onClick={() => setTeacherOpen(false)}>收合核對表單</button></div>
                <p className="teacher-explainer">以下座標均以原圖左上角為 (0, 0) 的像素值填寫。校正後會重新驗證，並以新的教師核對場景保存；沒有填入的資訊不會自動補猜。</p>
                <p className="teacher-jump"><a href="#teacher-pick-target">前往原圖逐點標記</a>，或直接在下方輸入。每軸盡量選相距較遠的兩點，加上中間一點作檢查。</p>
                <form className="teacher-form" onSubmit={(event) => void submitTeacher(event)}>
                  <fieldset><legend>圖框像素位置</legend><div className="field-grid four-columns">{(["left", "top", "right", "bottom"] as const).map((key) => <label key={key}>{({ left: "左", top: "上", right: "右", bottom: "下" })[key]}<input id={`teacher-box-${key}`} inputMode="numeric" type="number" value={plotBox[key]} onChange={(event) => setPlotBox((box) => ({ ...box, [key]: event.target.value }))} required /></label>)}</div></fieldset>
                  <div className="tick-groups"><TickEditor title="x 軸刻度" rows={xTicks} axis="x" onChange={updateTick} /><TickEditor title="y 軸刻度" rows={yTicks} axis="y" onChange={updateTick} /></div>
                  <fieldset><legend>兩條直線端點（像素）</legend><p className="microcopy">每條線請提供不同 x 的兩個端點，並核對線名與實際顏色。</p>{lines.map((line, index) => <div className="line-editor" key={index}><div className="line-editor-title"><strong>線 {index === 0 ? "A" : "B"}</strong><label>顯示名稱<input maxLength={24} value={line.display_name} onChange={(event) => updateLine(index, "display_name", event.target.value)} required /></label><label>顏色<input type="color" value={line.color_hex} onChange={(event) => updateLine(index, "color_hex", event.target.value)} aria-label={`線 ${index === 0 ? "A" : "B"} 顏色`} /></label></div><div className="field-grid four-columns">{(["x1", "y1", "x2", "y2"] as const).map((key) => <label key={key}>{({ x1: "端點一 x", y1: "端點一 y", x2: "端點二 x", y2: "端點二 y" })[key]}<input id={key === "x1" || key === "x2" ? `teacher-line-${index}-point-${key === "x1" ? 0 : 1}` : undefined} type="number" step="any" inputMode="decimal" value={line[key]} onChange={(event) => updateLine(index, key, event.target.value)} required /></label>)}</div></div>)}</fieldset>
                  <label className="reason-field">核對原因<textarea maxLength={200} minLength={3} value={teacherReason} onChange={(event) => setTeacherReason(event.target.value)} placeholder="例如：原圖刻度辨識錯誤，依教師版教材重新核對。" required /></label>
                  <label className="confirm-field"><input type="checkbox" checked={confirmedTeacher} onChange={(event) => setConfirmedTeacher(event.target.checked)} /><span>我已依原圖核對上述資料，並確認送出教師校正。</span></label>
                  <div className="teacher-actions"><p>此場景將標示為「教師核對模式」，不會列入自動解析結果。</p><button className="primary-button" type="submit" disabled={Boolean(busy) || !confirmedTeacher}>送出並重新驗證</button></div>
                </form>
              </section>
            )}

            {scene && <section className="evidence-section" aria-labelledby="evidence-title"><div className="subsection-heading"><div><p className="eyebrow"><Icon name="ruler" />可追查資料</p><h3 id="evidence-title">圖表證據與檢查</h3></div><button type="button" className="text-button" aria-expanded={expandedEvidence} aria-controls="evidence-content" onClick={() => setExpandedEvidence((open) => !open)}>{expandedEvidence ? "收合證據" : "展開證據"}</button></div><p className="evidence-intro">查看圖框、刻度檢查、線條擬合與影像附件。</p>{expandedEvidence && <div id="evidence-content" className="evidence-content"><EvidenceView scene={scene} evidence={evidence} imageUrl={previewUrl} evidenceUrls={evidenceUrls} onToggle={toggleEvidence} /></div>}</section>}
        <section className="evaluation-section" id="evaluation" aria-labelledby="evaluation-title"><div className="subsection-heading"><div><p className="eyebrow"><Icon name="ruler" />可追查研究資料</p><h2 id="evaluation-title">封存評測與消融證據</h2></div><button type="button" className="quiet-button" aria-expanded={evaluationOpen} aria-controls="evaluation-content" onClick={() => void toggleEvaluationPanel()}>{evaluationOpen ? "收合評測證據" : "載入評測證據"}</button></div><p className="evidence-intro">查閱各項測試的題數、結果、檔案雜湊與模型來源。</p>{evaluationOpen && <div id="evaluation-content" className="evaluation-body">{evaluationLoading && <p role="status" aria-live="polite">正在讀取封存評測摘要…</p>}{evaluationError && <div className="evaluation-error" role="alert"><p>{evaluationError}</p><button type="button" className="text-button" onClick={() => void loadEvaluationPanel()}>重試讀取</button></div>}{evaluationSummary && <EvaluationView summary={evaluationSummary} />}</div>}</section>
        </details>
        <footer className="footer"><span>GraphVoice · 學生工作台</span><a href="#top">回到頁首</a></footer>
      </main>

      <dialog className="confirm-dialog" ref={dialogRef} aria-labelledby="clear-title" onCancel={(event) => { event.preventDefault(); closeClearDialog(); }}>
        <div className="dialog-content"><p className="eyebrow"><Icon name="ruler" />清除本次工作階段</p><h2 id="clear-title">要清除目前圖表嗎？</h2><p>場景、問答記錄、原圖與語音暫存會一併清除。{sessionAvailable && "本頁的 OpenAI 設定也會清除。"}這項操作無法復原。</p><div className="dialog-actions"><button type="button" className="quiet-button" autoFocus onClick={() => closeClearDialog()}>保留圖表</button><button type="button" className="danger-button" onClick={() => void clearScene()}>清除所有資料</button></div></div>
      </dialog>
    </>
  );
}

function ReadSteps({ scene }: { scene: Record<string, unknown> }) {
  const axes = axesOf(scene);
  const box = record(scene.plot_box_px);
  const quality = record(scene.quality);
  const ready = quality.status === "ready";
  const thresholds = record(quality.threshold_results);
  const limits = record(thresholds.tick_residual_limits);
  return <div className="reading">
    <ol>
      <li>{scene.plot_box_px ? "找到圖框" : "無法確認圖框"}</li>
      {(["x", "y"] as const).map(key => {
        const axis = axes[key];
        const checks = array(axis.independent_checks);
        const values = [...array(axis.anchors), ...checks].map(t => Number(t.value)).sort((a,b) => a-b);
        const residuals = checks.map(t => Math.abs(Number(t.residual)));
        const limit = typeof limits[key] === "number" ? limits[key] : undefined;
        const digits = limit && limit > 0 ? Math.max(2, 1 - Math.floor(Math.log10(limit))) : 2;
        const maximum = Math.max(...residuals);
        const errorLabel = maximum > 0 && maximum < 0.5 * 10 ** -digits
          ? `小於 ${formatNumeric(10 ** -digits, digits)}`
          : `約 ${formatNumeric(maximum, digits)}`;
        const verified = axis.scale === "linear" && checks.length > 0 &&
          (scene.input_mode === "teacher_prepared" || thresholds.independent_tick_check === true);
        const failed = asArray(record(scene.quality).reason_codes).includes(`${key.toUpperCase()}_TICK_RESIDUAL`);
        return <li key={key}>{key} 軸刻度　{values.length ? values.join("、") : "無可用數值"}
          <p>第三刻度驗算{failed ? "不通過" : verified ? "通過" : "資料不足，無法確認"}
            {checks.length > 0 && `，最大誤差${errorLabel}`}
            {limit !== undefined && `，容許約 ${formatNumeric(limit, digits)} 以內`}
          </p>
        </li>;
      })}
      {array(scene.series).map(line => {
        const { m, b } = record(line.estimate);
        return <li key={text(line.id)} className="series-row">
          <div className="series-data">
            <strong className="series-name"><span className="series-swatch" style={{ "--line-color": text(line.color_hex) } as React.CSSProperties} aria-hidden="true" />{text(line.display_name)}{line.name_status !== "confirmed" && "（暫稱）"}</strong>
            {ready && typeof m === "number" && typeof b === "number" && <span className="tabular-nums">y ≈ {formatNumeric(m,4)}x {b < 0 ? "−" : "+"} {formatNumeric(Math.abs(b),4)}</span>}
            <span>x 可見範圍 {visibleRangesLabel(line.visible_x_intervals)}</span>
          </div>
        </li>;
      })}
      <li><strong>{ready ? "檢查完成，可以提問" : "暫時無法回答，請換圖或展開「教師與研究」核對"}</strong></li>
    </ol>
    <details className="axis-detail"><summary>查看圖表概述與兩軸刻度檢查</summary>
      <p>{describeScene(scene)}</p>
      {Boolean(scene.plot_box_px) && <p>圖框像素位置為左上（{String(box.left)}, {String(box.top)}）、右下（{String(box.right)}, {String(box.bottom)}）。</p>}
      <div className="axis-grid"><AxisSummary label="x 軸" axis={axes.x} /><AxisSummary label="y 軸" axis={axes.y} /></div>
    </details>
  </div>;
}

function AxisSummary({ label, axis }: { label: string; axis: Record<string, unknown> }) {
  const anchors = array(axis.anchors);
  const checks = array(axis.independent_checks);
  return <div className="axis-card">
    <strong>{label}<span className="axis-name">{text(axis.label, "名稱未確認")}{text(axis.unit) ? `（${text(axis.unit)}）` : ""}</span></strong>
    <span>可見範圍 <b className="tabular-nums">{rangeLabel(axis.domain)}</b></span>
    <small>線性狀態：{text(axis.scale) === "linear" ? "已檢查" : text(axis.scale) === "unsupported" ? "不支援" : "尚未確認"}</small>
    <div className="axis-counts"><small>校準刻度 {anchors.length} 個</small><small>獨立檢查 {checks.length} 個</small></div>
  </div>;
}

function ComparisonView({ comparison, scene }: { comparison: Record<string, unknown>; scene: Record<string, unknown> }) {
  const series = array(scene.series);
  const rows = asArray(comparison.series).map(record);
  const nameFor = (id: unknown) => {
    const line = series.find((item) => item.id === id);
    return text(line?.display_name, id === "series_a" ? "線 A" : id === "series_b" ? "線 B" : "線條");
  };
  const metric = text(comparison.metric);
  return <section className="comparison-view" aria-label={metric === "slope" ? "斜率比較細節" : "指定位置線條比較細節"}>
    <h5>{metric === "slope" ? `斜率比較${comparison.slope_mode === "increase" ? "（上升方向）" : "（陡峭程度）"}` : `x = ${formatNumeric(comparison.x, 2)} 的 y 值比較`}</h5>
    <dl>{rows.map((item, index) => <div key={text(item.series_id, String(index))}><dt>{nameFor(item.series_id)}</dt><dd>{metric === "slope" ? "斜率 " : "估計值 "}{formatNumeric(item.value, 2)}；範圍 {rangeLabel(item.range)}{text(item.direction) ? `；${directionLabel(text(item.direction))}` : ""}</dd></div>)}</dl>
    {text(comparison.higher) && <p>較高／較陡：{nameFor(comparison.higher)}</p>}
    {number(comparison.difference) !== undefined && <p>差值：{formatNumeric(comparison.difference, 2)}{comparison.difference_range ? `（範圍 ${rangeLabel(comparison.difference_range)}）` : ""}</p>}
  </section>;
}

function directionLabel(direction: string) {
  const labels: Record<string, string> = { rising: "由左至右上升", falling: "由左至右下降", horizontal: "近水平", uncertain: "方向不確定" };
  return labels[direction] ?? direction;
}

function explorationResultHasComparison(value: Record<string, unknown> | undefined) {
  const comparison = asRecord(value?.comparison);
  return Array.isArray(comparison?.series) && comparison.series.length === 2;
}

function EvaluationHighlights({ runs }: Pick<EvaluationSummary, "runs">) {
  const find = (run: string, id = "B") => runs.find(row => row.run_id === run)
    ?.conditions.find(row => row.id === id && row.status === "completed");
  const before = find("fresh-before");
  const after = find("fresh-patch");
  const direct = find("holdout-20261128-v3-safety", "A-codex-cli");
  const original = find("holdout-20261128-v3-safety");
  const count = (row: NonNullable<typeof before>) => `${row.correct} / ${row.eligible}`;
  return <>
    {before && after && <section className="evidence-block evaluation-highlights">
      <h4>換一批新圖，能答對多少？</h4>
      <p>用同一批新合成圖比較 2.5.1 和 2.6.1，範圍內答對題數從 <strong>{count(before)}</strong> 到 <strong>{count(after)}</strong>。</p>
      <p>新版錯答 {after.wrong} 題，未答 {after.eligible != null && after.answered != null ? after.eligible - after.answered : "—"} 題。範圍外安全拒答 {after.safe_refusal} / {after.out} 題。圖上刻度被蓋住時，仍可能需要老師協助。</p>
    </section>}
    {direct && original && <section className="evidence-block evaluation-highlights">
      <h4>直接問看圖模型，結果有何不同？</h4>
      <p>較早的 v3 實驗裡，直接問模型答對 {count(direct)} 題，當時的工作台答對 {count(original)} 題。</p>
      <p>遇到 {original.out} 道超範圍題，模型有 {direct.unsupported_numeric} 題給了無依據的數字，工作台有 {original.unsupported_numeric} 題。這次只比了一個模型，不能推論到所有教材。</p>
    </section>}
  </>;
}

function EvaluationView({ summary }: { summary: EvaluationSummary }) {
  const valueOrDash = (value: number | null | undefined) => value == null ? "—" : new Intl.NumberFormat("zh-Hant-TW").format(value);
  const kindLabel = (kind: string) => ({ ocr: "本機 OCR", asr: "語音辨識", vision_api: "視覺服務" }[kind] ?? kind);
  return <div className="evaluation-content">
    <EvaluationHighlights runs={summary.runs} />
    <p className="evidence-intro">以下由本機封存報告提供。B 是自動解析，A-codex-cli 是直接問看圖模型。未執行的計數用橫線表示。</p>
    <section className="evidence-block"><h4>圖表評測與消融</h4>{summary.runs.length ? summary.runs.map((run) => <article className="evaluation-run" key={run.run_id}>
      <div className="evaluation-run-heading"><h5>{run.run_id}</h5><span>{run.split} · {run.images} 張圖</span></div>
      <dl className="evaluation-hashes"><div><dt>設定 SHA-256</dt><dd>{run.config_sha256}</dd></div><div><dt>摘要 SHA-256</dt><dd>{run.summary_sha256}</dd></div><div><dt>資料清單 SHA-256</dt><dd>{run.manifest_sha256}</dd></div></dl>
      <div className="table-scroll" role="region" aria-label={`${run.run_id} 各條件評測表`} tabIndex={0}><table className="evaluation-table"><caption>{run.run_id} 各條件結果</caption><thead><tr><th scope="col">條件</th><th scope="col">狀態</th><th scope="col">問題</th><th scope="col">可答</th><th scope="col">已答</th><th scope="col">正確</th><th scope="col">錯答</th><th scope="col">範圍外</th><th scope="col">安全拒答</th><th scope="col">無根據數字</th></tr></thead><tbody>{run.conditions.map((condition) => <tr key={condition.id}><th scope="row">{condition.id}</th><td>{condition.status === "NOT_RUN" ? "未執行" : "已完成"}</td><td>{valueOrDash(condition.questions)}</td><td>{valueOrDash(condition.eligible)}</td><td>{valueOrDash(condition.answered)}</td><td>{valueOrDash(condition.correct)}</td><td>{valueOrDash(condition.wrong)}</td><td>{valueOrDash(condition.out)}</td><td>{valueOrDash(condition.safe_refusal)}</td><td>{valueOrDash(condition.unsupported_numeric)}</td></tr>)}</tbody></table></div>
      {run.conditions.some((condition) => condition.reason) && <ul className="evaluation-reasons">{run.conditions.filter((condition) => condition.reason).map((condition) => <li key={condition.id}>{condition.id}：{condition.reason}</li>)}</ul>}
    </article>) : <p className="empty-inline">封存資料未提供圖表評測紀錄。</p>}</section>
    <section className="evidence-block"><h4>模型與資料來源</h4>{summary.model_sources.length ? <ul className="evaluation-sources">{summary.model_sources.map((source) => <li key={`${source.kind}-${source.name}`}><strong>{source.name}</strong><span>{kindLabel(source.kind)} · {source.status === "NOT_RUN" ? "未執行" : "已記錄"}</span><a href={source.source_url} target="_blank" rel="noreferrer">查看來源</a><code>{source.sha256 ?? "未提供 SHA-256"}</code></li>)}</ul> : <p className="empty-inline">封存資料未提供模型來源清單。</p>}</section>
    <section className="evidence-block"><h4>繁中數學語音辨識</h4>{summary.asr ? <dl className="evaluation-asr"><div><dt>封存 run</dt><dd>{summary.asr.run_id}</dd></div><div><dt>語句數</dt><dd>{summary.asr.phrase_count}</dd></div><div><dt>核對項目</dt><dd>{summary.asr.checks}</dd></div><div><dt>無提示錯誤</dt><dd>{summary.asr.no_prompt_errors}</dd></div><div><dt>數學提示錯誤</dt><dd>{summary.asr.math_prompt_errors}</dd></div><div><dt>資料 SHA-256</dt><dd>{summary.asr.manifest_sha256}</dd></div></dl> : <p className="empty-inline">封存資料未提供語音辨識評測。</p>}</section>
  </div>;
}

function Overlay({ scene, layers, latestResult, teacherOpen, plotBox, xTicks, yTicks, lines }: {
  scene: Record<string, unknown>; layers: EvidenceLayers; latestResult: Record<string, unknown> | undefined; teacherOpen: boolean;
  plotBox: Record<string, string>; xTicks: TickDraft[]; yTicks: TickDraft[]; lines: LineDraft[];
}) {
  const size = record(scene.image_size);
  const width = number(size.width);
  const height = number(size.height);
  if (!width || !height) return null;
  const box = record(scene.plot_box_px);
  const previewBox = teacherOpen ? {
    left: plotBox.left.trim() ? Number(plotBox.left) : undefined,
    top: plotBox.top.trim() ? Number(plotBox.top) : undefined,
    right: plotBox.right.trim() ? Number(plotBox.right) : undefined,
    bottom: plotBox.bottom.trim() ? Number(plotBox.bottom) : undefined,
  } : box;
  const tickEvidence = array(scene.evidence).filter((item) => item.kind === "ocr_tick" && item.bbox_px);
  const fittedLines = array(scene.series);
  const axes = axesOf(scene);
  const result = latestResult ?? {};
  const comparison = record(result.comparison);
  const hasComparison = Object.keys(comparison).length > 0;
  const canShowComparison = hasComparison && comparison.metric === "y" && number(comparison.x) !== undefined && ["answered", "uncertain"].includes(text(result.status));
  const canShowValues = text(result.status) === "answered" && number(record(result.values).x) !== undefined && number(record(result.values).y) !== undefined;
  const projectedPoints: { x: number; y: number; label: string; seriesId?: string }[] = [];
  if (layers.latestResult && canShowComparison) {
    const x = projectAxisValue(Number(comparison.x), axes.x.mapping);
    if (x !== undefined) asArray(comparison.series).map(record).forEach((item) => {
      const y = projectAxisValue(Number(item.value), axes.y.mapping);
      if (y !== undefined) projectedPoints.push({ x, y, label: text(fittedLines.find(line => line.id === item.series_id)?.display_name, "線條"), seriesId: text(item.series_id) });
    });
  } else if (layers.latestResult && canShowValues) {
    const values = record(result.values);
    const x = projectAxisValue(Number(values.x), axes.x.mapping);
    const y = projectAxisValue(Number(values.y), axes.y.mapping);
    if (x !== undefined && y !== undefined) projectedPoints.push({ x, y, label: "答案位置", seriesId: text(values.series_id) || undefined });
  }
  const sensitivity = record(result.sensitivity);
  const xRange = projectInterval(sensitivity.x_range, axes.x.mapping);
  const yRange = projectInterval(sensitivity.y_range, axes.y.mapping);
  const sensitivityRect = result.status === "answered" && layers.sensitivity && xRange && yRange
    ? { x: xRange[0], y: yRange[0], width: xRange[1] - xRange[0], height: yRange[1] - yRange[0] }
    : undefined;
  const teacherPoints: { x: number; y: number; label: string }[] = [];
  if (teacherOpen) {
    const addDraft = (x: string, y: string, label: string) => {
      if (!x.trim() || !y.trim()) return;
      const px = number(Number(x)); const py = number(Number(y));
      if (px !== undefined && py !== undefined) teacherPoints.push({ x: px, y: py, label });
    };
    addDraft(plotBox.left, plotBox.top, "圖框左上"); addDraft(plotBox.right, plotBox.bottom, "圖框右下");
    xTicks.forEach((tick, index) => addDraft(tick.pixel, plotBox.bottom, `x${index + 1}`));
    yTicks.forEach((tick, index) => addDraft(plotBox.left, tick.pixel, `y${index + 1}`));
    lines.forEach((line, index) => {
      addDraft(line.x1, line.y1, `線 ${index ? "B" : "A"}-1`);
      addDraft(line.x2, line.y2, `線 ${index ? "B" : "A"}-2`);
    });
  }
  return <svg className="evidence-overlay" viewBox={`0 0 ${width} ${height}`} aria-hidden="true" focusable="false">
    {layers.frame && number(previewBox.right) !== undefined && number(previewBox.left) !== undefined && number(previewBox.bottom) !== undefined && number(previewBox.top) !== undefined && <rect x={Number(previewBox.left)} y={Number(previewBox.top)} width={Number(previewBox.right) - Number(previewBox.left)} height={Number(previewBox.bottom) - Number(previewBox.top)} className="overlay-plot"/>}
    {layers.ticks && tickEvidence.map((item) => {
      const tickBox = record(item.bbox_px);
      const left = number(tickBox.left); const top = number(tickBox.top); const right = number(tickBox.right); const bottom = number(tickBox.bottom);
      if (left === undefined || top === undefined || right === undefined || bottom === undefined) return null;
      const label = text(item.raw_text) || (number(item.numeric_candidate) !== undefined ? formatNumeric(item.numeric_candidate, 2) : "刻度候選");
      const boxPadding = 5;
      return <g key={text(item.id)}>
        <rect x={left - boxPadding} y={top - boxPadding} width={right - left + 2 * boxPadding} height={bottom - top + 2 * boxPadding} className="overlay-tick"><title>{`OCR 讀值 ${label}`}</title></rect>
      </g>;
    })}
    {(layers.fittedLines || layers.endpoints) && fittedLines.flatMap((line, index) => {
      const endpoints = asArray(line.pixel_endpoints).map(record);
      if (endpoints.length < 2) return [];
      const first = endpoints[0]; const last = endpoints[1];
      const x1 = number(first.x); const y1 = number(first.y); const x2 = number(last.x); const y2 = number(last.y);
      if (x1 === undefined || y1 === undefined || x2 === undefined || y2 === undefined) return [];
      const label = text(line.display_name, index === 0 ? "線 A" : "線 B");
      return [<g key={text(line.id, label)} className="overlay-series">
        {layers.fittedLines && <>
          <line className="overlay-line-outline" x1={x1} y1={y1} x2={x2} y2={y2}/>
          <line className="overlay-fitted-line" x1={x1} y1={y1} x2={x2} y2={y2}/>
        </>}
        {layers.endpoints && <>
          <circle cx={x1} cy={y1} r={4}/><circle cx={x2} cy={y2} r={4}/>
          <text x={x1 + 8} y={y1 - 12}>{label}</text>
        </>}
      </g>];
    })}
    {sensitivityRect && <rect className="overlay-sensitivity" {...sensitivityRect}/>}
    {projectedPoints.map((point, index) => <g key={`${point.seriesId ?? "result"}-${index}`} className="overlay-result"><circle cx={point.x} cy={point.y} r={6}/><text x={point.x + 8} y={point.y - 8}>{point.label}</text></g>)}
    {teacherOpen && lines.map((line, index) => {
      const x1 = line.x1.trim() ? Number(line.x1) : undefined; const y1 = line.y1.trim() ? Number(line.y1) : undefined;
      const x2 = line.x2.trim() ? Number(line.x2) : undefined; const y2 = line.y2.trim() ? Number(line.y2) : undefined;
      return x1 !== undefined && y1 !== undefined && x2 !== undefined && y2 !== undefined && [x1, y1, x2, y2].every(Number.isFinite)
        ? <line key={`draft-${index}`} x1={x1} y1={y1} x2={x2} y2={y2} className="overlay-draft-line"/>
        : null;
    })}
    {teacherPoints.map((point, index) => <g className="overlay-teacher-point" key={`${point.label}-${index}`}><circle cx={point.x} cy={point.y} r={5}/><text x={point.x + 6} y={point.y - 6}>{point.label}</text></g>)}
  </svg>;
}

function projectInterval(value: unknown, mappingValue: unknown): [number, number] | undefined {
  const interval = asArray(value);
  const min = number(interval[0]); const max = number(interval[1]);
  if (min === undefined || max === undefined || min > max) return undefined;
  const first = projectAxisValue(min, mappingValue); const last = projectAxisValue(max, mappingValue);
  return first === undefined || last === undefined ? undefined : [Math.min(first, last), Math.max(first, last)];
}

function projectAxisValue(value: number, mappingValue: unknown): number | undefined {
  const mapping = asRecord(mappingValue);
  const a = number(mapping?.a); const b = number(mapping?.b);
  return a === undefined || b === undefined ? undefined : projectValueToPixel(value, { a, b });
}

function EvidenceView({ scene, evidence, imageUrl, evidenceUrls, onToggle }: { scene: Record<string, unknown>; evidence: Record<string, unknown>[]; imageUrl: string | undefined; evidenceUrls: Record<string, string>; onToggle: (item: Record<string, unknown>) => void }) {
  const { x, y } = axesOf(scene);
  const quality = record(scene.quality);
  const checks = record(quality.axis_checks);
  const imageWidth = number(record(scene.image_size).width) || 880;
  const imageHeight = number(record(scene.image_size).height) || 722;
  const fittedSeries = array(scene.series);
  const corrections = array(scene.corrections);
  const residuals = [x, y].flatMap((axis, index) => array(axis.independent_checks).map((item) => ({ axis: index === 0 ? "x" : "y", pixel: item.pixel, value: item.value, residual: item.residual, evidence_id: item.evidence_id })));
  return <>
    <div className="evidence-summary"><div><strong>品質結果</strong><span>{qualityLabel(scene)}</span></div><div><strong>設定版本</strong><span>{text(quality.config_version, "未提供")}</span></div><div><strong>校正檢查</strong><span>{Object.keys(checks).length ? `${Object.keys(checks).length} 項檢查資料` : "沒有檢查摘要"}</span></div></div>
    <section className="evidence-block"><h4>教師核對稽核</h4>{corrections.length ? <div className="table-scroll" role="region" aria-label="教師核對稽核表" tabIndex={0}><table><thead><tr><th scope="col">欄位</th><th scope="col">原值</th><th scope="col">核對後</th><th scope="col">原因</th><th scope="col">時間</th></tr></thead><tbody>{corrections.map((item, index) => <tr key={`${text(item.field_path)}-${index}`}><th scope="row">{text(item.field_path, "未提供")}</th><td>{auditValue(item.old_value)}</td><td>{auditValue(item.new_value)}</td><td>{text(item.reason, "未提供")}</td><td>{text(item.confirmed_at, "未提供")}</td></tr>)}</tbody></table></div> : <p className="empty-inline">此場景沒有教師核對紀錄。</p>}</section>
    <section className="evidence-block"><h4>刻度與殘差</h4>{residuals.length ? <div className="table-scroll" role="region" aria-label="刻度殘差表" tabIndex={0}><table><thead><tr><th scope="col">座標軸</th><th scope="col">像素位置</th><th scope="col">刻度值</th><th scope="col">殘差</th><th scope="col">證據編號</th></tr></thead><tbody>{residuals.map((item, index) => <tr key={`${item.axis}-${index}`}><th scope="row">{item.axis} 軸檢查點</th><td className="tabular-nums">{number(item.pixel) ?? "未提供"}</td><td className="tabular-nums">{number(item.value) ?? "未提供"}</td><td className="tabular-nums">{number(item.residual) ?? "未提供"}</td><td>{text(item.evidence_id, "未提供")}</td></tr>)}</tbody></table></div> : <p className="empty-inline">沒有刻度殘差資料。</p>}</section>
    <section className="evidence-block"><h4>直線擬合檢查</h4>{fittedSeries.length ? <div className="table-scroll" role="region" aria-label="直線擬合檢查表" tabIndex={0}><table><thead><tr><th scope="col">線條</th><th scope="col">有效抽樣點</th><th scope="col">擬合殘差（px）</th><th scope="col">誤差範圍（px）</th><th scope="col">品質狀態</th><th scope="col">證據編號</th></tr></thead><tbody>{fittedSeries.map((line, index) => <tr key={text(line.id, String(index))}><th scope="row">{text(line.display_name, `線 ${index === 0 ? "A" : "B"}`)}</th><td className="tabular-nums">{number(line.point_count) ?? "未提供"}</td><td className="tabular-nums">{number(line.fit_residual_px) ?? "未提供"}</td><td className="tabular-nums">{number(line.error_px) ?? "未提供"}</td><td>{text(line.quality_status, "未提供")}</td><td>{asArray(line.evidence_ids).filter((id): id is string => typeof id === "string").join("、") || "未提供"}</td></tr>)}</tbody></table></div> : <p className="empty-inline">沒有直線擬合資料。</p>}</section>
    <section className="evidence-block">
      <h4>原圖與可用影像證據</h4>
      {imageUrl && <figure className="original-evidence"><Image src={imageUrl} alt="原始座標圖；上方解析摘要提供長描述。" width={imageWidth} height={imageHeight} unoptimized /><figcaption>原始上傳圖片</figcaption></figure>}
      {evidence.length ? <ul className="evidence-list">{evidence.map((item, index) => {
        const id = text(item.id, String(index));
        const bbox = record(item.bbox_px);
        const artifactId = text(item.artifact_id);
        const url = evidenceUrls[id];
        return <li key={id}>
          <div className="evidence-meta"><strong>{evidenceKind(text(item.kind))}</strong><span>來源：{text(item.source, "未提供")}</span><span>區域：{bbox.left !== undefined ? `${bbox.left}, ${bbox.top} 到 ${bbox.right}, ${bbox.bottom} px` : "無座標框"}</span>{text(item.raw_text) && <span>原始文字候選：{text(item.raw_text)}</span>}{number(item.numeric_candidate) !== undefined && <span>數值候選：{number(item.numeric_candidate)}</span>}</div>
          {artifactId ? <button type="button" className="text-button" onClick={() => void onToggle(item)}>{url ? "隱藏附件" : "載入附件"}</button> : <span className="microcopy">未提供影像附件</span>}
          {url && <figure className="artifact-image"><Image src={url} alt={`${evidenceKind(text(item.kind))}影像證據，來源 ${text(item.source, "未提供")}`} width={imageWidth} height={imageHeight} unoptimized /><figcaption>影像附件 · {artifactId}</figcaption></figure>}
        </li>;
      })}</ul> : <p className="empty-inline">目前沒有影像證據。</p>}
    </section>
  </>;
}

function evidenceKind(kind: string) {
  const labels: Record<string, string> = { plot_box: "圖框", ocr_tick: "OCR 刻度候選", legend: "圖例", mask: "色彩遮罩", sample_points: "抽樣點", fit: "擬合線", quality_check: "品質檢查" };
  return labels[kind] || kind || "證據";
}

function auditValue(value: unknown) {
  if (value == null) return "未提供";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") return String(value);
  try { return JSON.stringify(value); } catch { return "無法顯示"; }
}

function AnswerCard({ result, scene, speechCapability, onPlay, onStop, playing, blocked }: { blocked: boolean; result: Record<string, unknown>; scene: Record<string, unknown>; speechCapability: string; onPlay: () => void; onStop: () => void; playing: boolean }) {
  const status = text(result.status);
  const values = record(result.values);
  const precision = record(result.precision);
  const sensitivity = record(result.sensitivity);
  const ids = asArray(result.evidence_ids).filter((id): id is string => typeof id === "string");
  const idsUsed = new Set(ids);
  const axes = axesOf(scene);
  const tickBasis = (["x", "y"] as const).flatMap((axis) => {
    const ticks = [...array(axes[axis].anchors), ...array(axes[axis].independent_checks)];
    const count = new Set(ticks.map((tick) => text(tick.evidence_id)).filter((id) => idsUsed.has(id))).size;
    return count ? [`${axis} 軸 ${count} 個刻度`] : [];
  });
  const series = array(scene.series);
  const lineBasis = series
    .filter((line) => asArray(line.evidence_ids).some((id) => idsUsed.has(text(id))))
    .map((line) => text(line.display_name, "已辨識的直線"));
  const basis = [...tickBasis, ...lineBasis];
  const x = number(values.x) !== undefined ? formatNumeric(values.x, number(precision.x) ?? 6) : undefined;
  const y = number(values.y) !== undefined ? formatNumeric(values.y, number(precision.y) ?? 6) : undefined;
  const lineName = series.find((line) => line.id === values.series_id)?.display_name;
  const hasXRange = status === "answered" && Array.isArray(sensitivity.x_range);
  const hasYRange = status === "answered" && Array.isArray(sensitivity.y_range);
  const method = status === "answered" ? text(record(result.intent).intent) : "";
  const answerId = `answer-${text(result.result_id, "latest")}`;
  return <article className={`answer-card answer-${status}`} aria-labelledby={answerId}>
    <div className="answer-header">
      <span className={`answer-status status-${status}`}><Icon name={status === "answered" ? "check" : "warning"} />{RESULT_LABELS[status] || "分析結果"}</span>
      <span className="answer-source">{text(result.source_mode) === "teacher_prepared" ? "教師核對資料" : "自動解析資料"}</span>
    </div>
    <p className="answer-question">你的問題：{text(result.question_text, text(record(result.intent).intent))}</p>
    <h3 id={answerId}>{text(result.display_text, "沒有可顯示的文字答案。")}</h3>
    {(x !== undefined || y !== undefined) && <div className="answer-values">
      <p className="answer-coordinate tabular-nums">{x !== undefined && y !== undefined ? `(${x}, ${y})` : x !== undefined ? `x = ${x}` : `y = ${y}`}</p>
      {typeof lineName === "string" && <span>{lineName}</span>}
    </div>}
    {explorationResultHasComparison(result) && <ComparisonView comparison={record(result.comparison)} scene={scene} />}
    {(hasXRange || hasYRange) && <div className="sensitivity-note">
      <p className="sensitivity-ranges"><strong>敏感度範圍：</strong>
        {hasXRange && <span className="tabular-nums">x {rangeLabel(sensitivity.x_range, 2)}{hasYRange ? "；" : ""}</span>}
        {hasYRange && <span className="tabular-nums">y {rangeLabel(sensitivity.y_range, 2)}</span>}
      </p>
      <p>像素或刻度稍有偏差時，答案可能落在這個範圍。這不是統計信賴區間。</p>
    </div>}
    {ids.length > 0 && <div className="answer-evidence">
      {basis.length > 0 && <p><strong>依據：</strong>{basis.join("、")}</p>}
      {(method === "intersection" || method === "read_y") && <details className="answer-evidence-details">
        <summary>這個答案怎麼算？</summary>
        <p>{method === "intersection"
          ? "交點的 x 和 y 在兩條線上都一樣。令兩條線的 mx ＋ b 相等，先解出 x，再代回其中一條求 y，最後檢查交點有沒有落在兩條可見線段上。"
          : "把你指定的 x 代入 y ＝ mx ＋ b。m 是斜率，b 是 y 截距。只在看得到這條線的地方查值。"}</p>
        <p>{text(result.source_mode) === "teacher_prepared" ? "依教師確認的端點" : "依彩線取樣點"}估算直線。微調刻度與線段位置，重算 {number(sensitivity.perturbations)} 次，觀察結果的變動範圍。</p>
      </details>}
      <details className="answer-evidence-details">
        <summary>查看證據編號</summary>
        <ul>{ids.map((id, index) => <li key={`${id}-${index}`}><code>{id}</code></li>)}</ul>
      </details>
    </div>}
    {asArray(result.reason_codes).length > 0 && <p className="answer-reasons">{asArray(result.reason_codes).map((code) => typeof code === "string" ? reasonLabel(code) : "").filter(Boolean).join("；")}</p>}
    <div className="answer-actions">
      <button type="button" className="quiet-button" disabled={blocked || speechCapability === "unavailable"} onClick={playing ? onStop : onPlay}
        aria-label={playing ? "停止朗讀答案" : speechCapability === "browser" ? "使用本機瀏覽器語音朗讀答案" : "朗讀答案"}>
        <Icon name={playing ? "stop" : "play"} />
        {playing ? "停止朗讀" : speechCapability === "browser" ? "本機瀏覽器語音朗讀" : "朗讀答案"}
      </button>
      <span>{speechCapability === "unavailable" ? "朗讀暫不可用" : "按 Esc 停止朗讀"}</span>
    </div>
  </article>;
}

function AudioTools({ recording, recordSeconds, audioDraft, transcript, transcriptHints, transcriptConfirmed, audioMessage, audioBusy, transcriptionCapability, onStart, onStop, onCancel, onConfirm, onSend, onTranscript, onUseTranscript }: {
  recording: boolean; recordSeconds: number; audioDraft: Blob | undefined; transcript: string | undefined; transcriptHints: string[]; transcriptConfirmed: boolean; audioMessage: string; audioBusy: string;
  transcriptionCapability: string;
  onStart: () => void; onStop: () => void; onCancel: () => void; onConfirm: (checked: boolean) => void; onSend: () => void; onTranscript: (value: string) => void; onUseTranscript: () => void;
}) {
  const sourceDisclosure = transcriptionCapability === "openai"
    ? "確認送出後，錄音會送到 OpenAI 轉成文字。"
    : transcriptionCapability === "local_whisper"
      ? "確認後才會將錄音送至本機 Whisper 轉成文字。"
      : "目前沒有可用的語音轉寫服務；請直接使用文字輸入。";
  return <section className="audio-tools" aria-labelledby="audio-title">
    <div className="audio-heading">
      <div>

        <h3 id="audio-title">語音輸入</h3>
        {(!hosted || transcriptionCapability === "unavailable") && <p id="audio-disclosure">{sourceDisclosure}</p>}
      </div>
      <span className="audio-clock" aria-live="off">{recording ? `00:${String(recordSeconds).padStart(2, "0")}` : "最長 00:30"}</span>
    </div>
    <div className="audio-controls">
      <button type="button" className={recording ? "quiet-button recording-button" : "quiet-button"}
        onClick={() => { if (recording) onStop(); else if (!audioBusy) onStart(); }}
        disabled={transcriptionCapability === "unavailable"}
        aria-disabled={Boolean(audioBusy) || transcriptionCapability === "unavailable"}
        aria-describedby={!hosted || transcriptionCapability === "unavailable" ? "audio-disclosure" : undefined}>
        <Icon name={recording ? "stop" : "microphone"} />{recording ? "停止錄音" : audioDraft ? "重新錄音" : "開始錄音"}
      </button>
      {audioBusy === "requesting-microphone" && <button type="button" className="text-button" onClick={onCancel}>取消麥克風請求</button>}
      {recording && <button type="button" className="text-button" onClick={onCancel}>取消並清除錄音</button>}
    </div>
    {audioDraft && <div className="transcript-confirm">
      {!hosted && <label>
        <input type="checkbox" checked={transcriptConfirmed} aria-describedby="audio-disclosure" onChange={(event) => onConfirm(event.target.checked)} />
        <span>我已閱讀上方轉寫服務資訊，並確認將這段錄音送出轉成文字。</span>
      </label>}
      <button type="button" className="text-button" onClick={onCancel}>丟棄錄音</button>
      <button type="button" className="small-primary" disabled={(!hosted && !transcriptConfirmed) || Boolean(audioBusy)} onClick={onSend}>
        {audioBusy === "transcribing" ? "轉寫中…" : "確認並轉成文字"}
      </button>
    </div>}
    {transcript !== undefined && <div className="transcript-panel">
      <label htmlFor="transcript-input">可編輯逐字稿</label>
      <textarea id="transcript-input" rows={2} value={transcript} aria-describedby="transcript-help" onChange={(event) => onTranscript(event.target.value)} />
      <p id="transcript-help" className="microcopy">請特別確認負號、小數與線名，再決定是否帶入問題欄。</p>
      {transcriptHints.length > 0 && <p className="transcript-hints">建議核對：{transcriptHints.join("、")}</p>}
      <button type="button" className="small-primary" disabled={!transcript.trim()} onClick={onUseTranscript}>帶入問題欄，檢查後再送出</button>
    </div>}
    {audioMessage && <p className="audio-message" role="status" aria-live="polite">{audioMessage}</p>}
  </section>;
}

function TickEditor({ title, rows, axis, onChange }: { title: string; rows: TickDraft[]; axis: "x" | "y"; onChange: (axis: "x" | "y", index: number, key: keyof TickDraft, value: string) => void }) {
  return <fieldset><legend>{title}</legend><p className="microcopy">像素位置與對應數值；至少兩個點，第三個可作獨立檢查。</p><div className="tick-table"><span>位置（px）</span><span>刻度數值</span>{rows.map((tick, index) => <div className="tick-row" key={index}><label className="visually-hidden" htmlFor={`${axis}-pixel-${index}`}>{title}第 {index + 1} 點像素位置</label><input id={`${axis}-pixel-${index}`} type="number" step="any" inputMode="decimal" value={tick.pixel} onChange={(event) => onChange(axis, index, "pixel", event.target.value)} /><label className="visually-hidden" htmlFor={`${axis}-value-${index}`}>{title}第 {index + 1} 點刻度數值</label><input id={`${axis}-value-${index}`} type="number" step="any" inputMode="decimal" value={tick.value} onChange={(event) => onChange(axis, index, "value", event.target.value)} /></div>)}</div></fieldset>;
}
