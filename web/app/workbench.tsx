"use client";

import { ChangeEvent, FormEvent, useCallback, useEffect, useRef, useState } from "react";
import Image from "next/image";
import {
  ApiError,
  asArray,
  asRecord,
  askScene,
  correctScene,
  createScene,
  deleteScene,
  fetchExample,
  getCapabilities,
  getExamples,
  health,
  readEvidence,
  synthesize,
  transcribe,
  type ExampleInfo,
  type SceneResponse,
  type TeacherInput,
} from "@/lib/api";

type ExampleItem = ExampleInfo;
type TickDraft = { pixel: string; value: string };
type LineDraft = { display_name: string; color_hex: string; x1: string; y1: string; x2: string; y2: string };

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
  UNSTABLE_INTERSECTION: "交點對像素誤差過於敏感",
  AMBIGUOUS_INTENT: "問題意思不明確",
  UNSUPPORTED_QUERY: "問題不在目前支援的圖內問答範圍",
  MISSING_CONTEXT: "尚無可供追問的已確認答案",
  NEEDS_REVIEW: "需要教師核對圖表資料",
  TEACHER_TWO_ANCHORS: "教師核對模式缺少必要的校準點",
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
  return new Intl.NumberFormat("zh-Hant-TW", { maximumFractionDigits: Math.max(0, Math.min(8, maximumFractionDigits)) }).format(numeric);
}

function responseScene(value: SceneResponse): Record<string, unknown> {
  return value.scene as unknown as Record<string, unknown>;
}

function axesOf(scene: Record<string, unknown>) {
  const axes = record(scene.axes);
  return { x: record(axes.x), y: record(axes.y) };
}

function rangeLabel(value: unknown): string {
  if (!Array.isArray(value) || value.length !== 2 || typeof value[0] !== "number" || typeof value[1] !== "number") return "尚未確認";
  const formatter = new Intl.NumberFormat("zh-Hant-TW", { maximumFractionDigits: 3 });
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
    return `${name}：${direction}。可見 x 範圍 ${rangeLabel(asArray(line.visible_x_intervals)[0])}。`;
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
  return "無法連上本機分析服務。請確認後端已啟動，再重新操作。";
}

function reasonLabel(code: string): string {
  const axisCode = code.match(/^([XY])_(.+)$/);
  const axis = axisCode?.[1] === "X" ? "x 軸" : axisCode?.[1] === "Y" ? "y 軸" : "";
  const base = axisCode?.[2] ?? code;
  const label = REASON_LABELS[base] ?? "目前無法可靠解析這張圖";
  return axis ? `${axis}：${label}` : label;
}

export default function Workbench() {
  const [examples, setExamples] = useState<ExampleItem[]>([]);
  const [backendReady, setBackendReady] = useState<boolean | undefined>();
  const [capabilities, setCapabilities] = useState<Record<string, unknown>>({});
  const [allowProviderForImage, setAllowProviderForImage] = useState(false);
  const [allowProviderForQuestion, setAllowProviderForQuestion] = useState(false);
  const [scene, setScene] = useState<Record<string, unknown>>();
  const [previewUrl, setPreviewUrl] = useState<string>();
  const [previewName, setPreviewName] = useState("");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [question, setQuestion] = useState("");
  const [results, setResults] = useState<Record<string, unknown>[]>([]);
  const [expandedEvidence, setExpandedEvidence] = useState(false);
  const [evidenceUrls, setEvidenceUrls] = useState<Record<string, string>>({});
  const [teacherOpen, setTeacherOpen] = useState(false);
  const [teacherReason, setTeacherReason] = useState("");
  const [confirmedTeacher, setConfirmedTeacher] = useState(false);
  const [xTicks, setXTicks] = useState<TickDraft[]>([{ pixel: "", value: "" }, { pixel: "", value: "" }, { pixel: "", value: "" }]);
  const [yTicks, setYTicks] = useState<TickDraft[]>([{ pixel: "", value: "" }, { pixel: "", value: "" }, { pixel: "", value: "" }]);
  const [plotBox, setPlotBox] = useState({ left: "", top: "", right: "", bottom: "" });
  const [lines, setLines] = useState<LineDraft[]>([
    { display_name: "線 A", color_hex: "#167A70", x1: "", y1: "", x2: "", y2: "" },
    { display_name: "線 B", color_hex: "#B7563B", x1: "", y1: "", x2: "", y2: "" },
  ]);
  const [audioDraft, setAudioDraft] = useState<Blob>();
  const [transcript, setTranscript] = useState("");
  const [transcriptHints, setTranscriptHints] = useState<string[]>([]);
  const [transcriptConfirmed, setTranscriptConfirmed] = useState(false);
  const [recording, setRecording] = useState(false);
  const [recordSeconds, setRecordSeconds] = useState(0);
  const [audioMessage, setAudioMessage] = useState("");
  const [audioBusy, setAudioBusy] = useState("");
  const [speechConsent, setSpeechConsent] = useState<Record<string, boolean>>({});

  const epoch = useRef(0);
  const microphoneRequestId = useRef(0);
  const speechRunId = useRef(0);
  const recordingEpochRef = useRef(0);
  const controllers = useRef(new Map<string, AbortController>());
  const sceneRef = useRef<string | undefined>(undefined);
  const previewRef = useRef<string | undefined>(undefined);
  const evidenceUrlsRef = useRef<Record<string, string>>({});
  const recorderRef = useRef<MediaRecorder | undefined>(undefined);
  const streamRef = useRef<MediaStream | undefined>(undefined);
  const chunksRef = useRef<Blob[]>([]);
  const recordTimerRef = useRef<number | undefined>(undefined);
  const playerRef = useRef<HTMLAudioElement | undefined>(undefined);
  const audioUrlRef = useRef<string | undefined>(undefined);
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
    controllers.current.get("speech")?.abort();
    controllers.current.delete("speech");
    playerRef.current?.pause();
    if (playerRef.current) playerRef.current.currentTime = 0;
    playerRef.current = undefined;
    if (audioUrlRef.current) URL.revokeObjectURL(audioUrlRef.current);
    audioUrlRef.current = undefined;
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
    setAudioBusy("");
  }, []);

  const stopRecorder = useCallback((discard: boolean) => {
    window.clearInterval(recordTimerRef.current);
    recordTimerRef.current = undefined;
    const stoppedEpoch = recordingEpochRef.current;
    const stoppedStream = streamRef.current;
    const recorder = recorderRef.current;
    recorderRef.current = undefined;
    if (discard) {
      setRecording(false);
      setAudioDraft(undefined);
      setTranscriptConfirmed(false);
      chunksRef.current = [];
    }
    if (recorder && recorder.state !== "inactive") {
      recorder.ondataavailable = (event) => {
        if (event.data.size && !discard) chunksRef.current.push(event.data);
      };
      recorder.onstop = () => {
        stoppedStream?.getTracks().forEach((track) => track.stop());
        if (streamRef.current === stoppedStream) streamRef.current = undefined;
        if (stoppedEpoch !== epoch.current) return;
        setRecording(false);
        if (!discard) {
          const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
          if (blob.size) {
            setAudioDraft(blob);
            setAudioMessage("錄音已停止，尚未送出。閱讀轉寫服務資訊並確認後再送出。");
          } else setAudioMessage("沒有收到錄音內容，請再試一次或改用文字輸入。");
        } else {
          chunksRef.current = [];
          setAudioDraft(undefined);
          setAudioMessage("錄音已取消，內容已清除。");
        }
      };
      recorder.stop();
    } else {
      streamRef.current?.getTracks().forEach((track) => track.stop());
      streamRef.current = undefined;
      setRecording(false);
    }
  }, []);

  const resetAudio = useCallback(() => {
    microphoneRequestId.current += 1;
    controllers.current.get("transcription")?.abort();
    if (recorderRef.current || streamRef.current) stopRecorder(true);
    setAudioDraft(undefined);
    setTranscript("");
    setTranscriptHints([]);
    setTranscriptConfirmed(false);
    setAudioMessage("");
    stopAudio();
  }, [stopAudio, stopRecorder]);

  const retireScene = useCallback((id: string | undefined) => {
    if (id) void deleteScene(id).catch(() => undefined);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void Promise.all([health(controller.signal), getCapabilities(controller.signal), getExamples(controller.signal)])
      .then((values) => {
        const caps = values[1];
        const rows = values[2];
        setBackendReady(true);
        setCapabilities(record(caps));
        setExamples(rows);
      })
      .catch((reason: unknown) => {
        if (!(reason instanceof DOMException && reason.name === "AbortError")) setBackendReady(false);
      });
    return () => {
      controller.abort();
      abortAll();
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
      if (sceneRef.current) void deleteScene(sceneRef.current).catch(() => undefined);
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
    setSpeechConsent({});
    setQuestion("");
    setExpandedEvidence(false);
    setTeacherOpen(false);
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
      const response = await createScene(file, file.name, controller.signal, allowProviderForImage);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("scene") !== controller) return;
      const parsed = responseScene(response);
      sceneRef.current = text(parsed.scene_id);
      setScene(parsed);
      setBusy("");
      seedTeacher(parsed);
    } catch (reason) {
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
        color_hex: text(row.color_hex, index ? "#B7563B" : "#167A70"),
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
    setSpeechConsent({});
    setQuestion("");
    setExpandedEvidence(false);
    setTeacherOpen(false);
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
      const response = await createScene(image, `${item.id}.png`, controller.signal, allowProviderForImage);
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("scene") !== controller) return;
      const parsed = responseScene(response);
      sceneRef.current = text(parsed.scene_id);
      setScene(parsed);
      setBusy("");
      seedTeacher(parsed);
    } catch (reason) {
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

  async function submitQuestion(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!scene || !question.trim()) return;
    stopAudio();
    setError("");
    setBusy("正在根據已檢查的圖表資料計算…");
    const currentEpoch = epoch.current;
    const controller = beginRequest("question");
    try {
      const previousId = text(results.at(-1)?.result_id) || undefined;
      const answer = record(await askScene(text(scene.scene_id), question.trim(), previousId, controller.signal, allowProviderForQuestion));
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("question") !== controller) return;
      setResults((items) => [...items, { ...answer, question_text: question.trim() }]);
      setQuestion("");
      setBusy("");
    } catch (reason) {
      if (currentEpoch === epoch.current && controllers.current.get("question") === controller) {
        if (!(reason instanceof DOMException && reason.name === "AbortError")) setError(apiErrorMessage(reason));
        setBusy("");
      }
    } finally {
      if (controllers.current.get("question") === controller) controllers.current.delete("question");
    }
  }

  async function submitTeacher(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!scene || !confirmedTeacher) return;
    const payload: TeacherInput = {
      plot_box_px: {
        left: Number(plotBox.left), top: Number(plotBox.top),
        right: Number(plotBox.right), bottom: Number(plotBox.bottom),
      },
      x_ticks: xTicks.map((tick) => ({ pixel: Number(tick.pixel), value: Number(tick.value) })),
      y_ticks: yTicks.map((tick) => ({ pixel: Number(tick.pixel), value: Number(tick.value) })),
      series: lines.map((line) => ({
        display_name: line.display_name.trim(),
        color_hex: line.color_hex,
        points: [{ x: Number(line.x1), y: Number(line.y1) }, { x: Number(line.x2), y: Number(line.y2) }],
      })) as TeacherInput["series"],
      reason: teacherReason.trim(),
      confirmed: true,
    };
    const hasAllDraftValues = Object.values(plotBox).every((value) => value.trim() !== "")
      && [xTicks, yTicks].every((ticks) => ticks.length >= 2 && ticks.every((tick) => tick.pixel.trim() !== "" && tick.value.trim() !== ""))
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
      setTeacherOpen(false);
      setConfirmedTeacher(false);
      setTeacherReason("");
      seedTeacher(parsed);
      setBusy("");
    } catch (reason) {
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
      chunksRef.current = [];
      recorderRef.current = recorder;
      recordingEpochRef.current = currentEpoch;
      recorder.ondataavailable = (event) => { if (event.data.size) chunksRef.current.push(event.data); };
      recorder.onstop = () => {
        stream.getTracks().forEach((track) => track.stop());
        streamRef.current = undefined;
        recorderRef.current = undefined;
        setRecording(false);
        const blob = new Blob(chunksRef.current, { type: recorder.mimeType || "audio/webm" });
        chunksRef.current = [];
        if (blob.size) {
          setAudioDraft(blob);
          setAudioMessage("錄音已停止。閱讀轉寫服務資訊並確認後再送出。");
        }
      };
      recorder.start();
      setRecording(true);
      setRecordSeconds(0);
      recordTimerRef.current = window.setInterval(() => {
        setRecordSeconds((seconds) => {
          if (seconds >= 29) stopRecorder(false);
          return Math.min(seconds + 1, 30);
        });
      }, 1000);
      setAudioBusy("");
      setAudioMessage("正在錄音，最長 30 秒。停止後可確認是否送出逐字稿轉換。");
    } catch {
      if (currentEpoch === epoch.current && requestId === microphoneRequestId.current) {
        setAudioBusy("");
        setAudioMessage("無法取得麥克風權限；請允許麥克風，或直接使用文字輸入。");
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
    if (!audioDraft || !transcriptConfirmed) return;
    setAudioBusy("transcribing");
    setAudioMessage("正在送出已確認的錄音轉寫請求…");
    const controller = beginRequest("transcription");
    const currentEpoch = epoch.current;
    try {
      const transcriptResponse = record(await transcribe(audioDraft, `question.${audioDraft.type.includes("mp4") ? "mp4" : "webm"}`, controller.signal));
      if (controller.signal.aborted || currentEpoch !== epoch.current || controllers.current.get("transcription") !== controller) return;
      setTranscript(text(transcriptResponse.text));
      setTranscriptHints(asArray(transcriptResponse.confirmation_hints).filter((hint): hint is string => typeof hint === "string"));
      setAudioMessage("逐字稿已產生，請確認負號、小數與線名，再填入問題欄送出。");
      setAudioDraft(undefined);
      setTranscriptConfirmed(false);
    } catch (reason) {
      if (currentEpoch === epoch.current && controllers.current.get("transcription") === controller && !(reason instanceof DOMException && reason.name === "AbortError")) setAudioMessage(apiErrorMessage(reason));
    } finally {
      if (currentEpoch === epoch.current && controllers.current.get("transcription") === controller) setAudioBusy("");
      if (controllers.current.get("transcription") === controller) controllers.current.delete("transcription");
    }
  }

  function useTranscript() {
    setQuestion(transcript);
    setAudioMessage("逐字稿已帶入問題欄；請檢查後再按「送出問題」。");
  }

  async function playResult(result: Record<string, unknown>, allowProvider: boolean) {
    stopAudio();
    const playId = speechRunId.current;
    const currentEpoch = epoch.current;
    const speechText = text(result.speech_text, text(result.display_text));
    if (!speechText) return;
    setAudioBusy("playing");
    const capability = text(capabilities.speech, "browser");
    if (capability !== "browser" && scene && text(result.result_id) && (capability !== "openai" || allowProvider)) {
      const controller = beginRequest("speech");
      try {
        const blob = await synthesize(text(scene.scene_id), text(result.result_id), controller.signal, capability === "openai" && allowProvider);
        if (controller.signal.aborted || playId !== speechRunId.current || currentEpoch !== epoch.current) return;
        const url = URL.createObjectURL(blob);
        audioUrlRef.current = url;
        const audio = new Audio(url);
        playerRef.current = audio;
        audio.onended = stopAudio;
        audio.onerror = () => {
          if (!controller.signal.aborted && playId === speechRunId.current && currentEpoch === epoch.current) fallbackSpeech(speechText);
        };
        await audio.play();
        if (controller.signal.aborted || playId !== speechRunId.current || currentEpoch !== epoch.current) return;
        setAudioBusy("playing");
        setAudioMessage("正在朗讀答案；答案文字仍保留在頁面上。");
        return;
      } catch (reason) {
        if (reason instanceof DOMException && reason.name === "AbortError") return;
        if (playId !== speechRunId.current || currentEpoch !== epoch.current || controller.signal.aborted) return;
        setAudioMessage("後端語音目前無法播放，改用瀏覽器語音（文字留在本機）。");
      } finally {
        if (controllers.current.get("speech") === controller) controllers.current.delete("speech");
      }
    }
    fallbackSpeech(speechText);
  }

  function fallbackSpeech(value: string) {
    stopAudio();
    if (!("speechSynthesis" in window)) {
      setAudioBusy("");
      setAudioMessage("此瀏覽器沒有可用的語音合成；答案文字仍可閱讀。");
      return;
    }
    const localVoice = window.speechSynthesis.getVoices().find((voice) => voice.localService && /^zh-(?:TW|Hant-TW)$/i.test(voice.lang));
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
      if (currentEpoch === epoch.current && controllers.current.get(`evidence-${evidenceId}`) === controller && !(reason instanceof DOMException && reason.name === "AbortError")) setError(apiErrorMessage(reason));
    } finally {
      if (controllers.current.get(`evidence-${evidenceId}`) === controller) controllers.current.delete(`evidence-${evidenceId}`);
    }
  }

  async function clearScene() {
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
    setSpeechConsent({});
    setQuestion("");
    setPreviewName("");
    setBusy("");
    setTeacherOpen(false);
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
      } catch {
        setError("本頁的圖表、問答與語音暫存已清除；本機 API 未確認後端刪除，暫存可能會依服務設定的 TTL 回收。請確認本機服務狀態。");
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

  const quality = scene ? record(scene.quality) : undefined;
  const reasons = quality ? asArray(quality.reason_codes).filter((reason): reason is string => typeof reason === "string") : [];
  const evidence = scene ? array(scene.evidence) : [];

  return (
    <>
      <a className="skip-link" href="#main-content">跳到主要內容</a>
      <header className="topbar">
        <a className="brand" href="#top">
          <span className="brand-mark" aria-hidden="true">gv</span>
          <span><strong>GraphVoice</strong><small>數理圖表語音助手</small></span>
        </a>
        <nav aria-label="主要導覽"><a href="#workflow">工作台</a><a href="#guide">使用說明</a></nav>
        <div className={`service-state ${backendReady === true ? "is-online" : backendReady === false ? "is-offline" : ""}`} role="status">
          <span aria-hidden="true" className="service-dot" />
          {backendReady === true ? "本機服務已連線" : backendReady === false ? "本機服務未連線" : "檢查本機服務中"}
        </div>
      </header>

      <main id="main-content" className="workspace" tabIndex={-1}>
        <section className="hero" id="top" aria-labelledby="page-title">
          <div className="hero-copy">
            <p className="eyebrow"><span className="eyebrow-rule" />自主查圖工作台</p>
            <h1 id="page-title">讓圖表，<span>說得清楚。</span></h1>
            <p className="hero-intro">選一張清晰的座標圖，先檢查刻度與線條，再用文字或語音詢問圖上的數學關係。</p>
          </div>
          <div className="hero-note" aria-label="使用原則">
            <span className="note-icon" aria-hidden="true">i</span>
            <p>答案只依已檢查的圖表資料計算。遇到看不清楚或超出可見範圍時，系統會說明限制。</p>
          </div>
        </section>

        <div className="workflow-head" id="workflow">
          <div><p className="eyebrow">圖表分析</p><h2>學生工作台</h2></div>
          <span className="privacy-note"><span aria-hidden="true">⌂</span> 本機服務 · 不需登入</span>
        </div>

        {!scene && (
          <section className="intake-card" aria-labelledby="choose-title">
            <div className="intake-main">
              <div className="step-number" aria-hidden="true">01</div>
              <div className="intake-content">
                <h3 id="choose-title">選擇一張座標圖</h3>
                <p>支援 PNG、JPEG。請使用清晰、完整，且含有兩條不同顏色直線的線性座標圖。</p>
                <label className="upload-button">
                  <input ref={uploadInputRef} type="file" accept="image/png,image/jpeg" onChange={onFileChange} aria-describedby="file-guidance" />
                  <span aria-hidden="true">↑</span> 從裝置選擇圖片
                </label>
                <p id="file-guidance" className="microcopy">圖片會傳至此頁設定的本機分析服務。請勿上傳含有個人資料或敏感教材的圖片。</p>
                  {capabilities.vision_provider === true && <label className="provider-consent"><input type="checkbox" checked={allowProviderForImage} onChange={(event) => setAllowProviderForImage(event.target.checked)} />我同意本次上傳將影像提供給管理者已設定的外部視覺服務。服務來源、條款及費用請先由管理者確認。</label>}
              </div>
              <div className="intake-illustration" aria-hidden="true">
                <span className="axis x-axis"/><span className="axis y-axis"/><span className="plot-line plot-line-a"/><span className="plot-line plot-line-b"/>
                <i className="point point-one"/><i className="point point-two"/>
              </div>
            </div>
            <div className="example-strip">
              <div><span className="example-label">或使用實際範例</span><span className="microcopy">範例圖片會送到同一個解析流程。</span></div>
              <div className="example-list" aria-label="可用圖表範例">
                {examples.length ? examples.map((item) => <button key={item.id} className="example-button" onClick={() => void chooseExample(item)} disabled={Boolean(busy)}>{item.title}<span aria-hidden="true">↗</span></button>) : <span className="microcopy">{backendReady === false ? "連線後會載入可用範例。" : "載入範例中…"}</span>}
              </div>
            </div>
          </section>
        )}

        {busy && <div className="progress-banner" role="status" aria-live="polite"><span className="progress-mark" aria-hidden="true" />{busy}</div>}
        {error && <div className="error-banner" role="alert"><strong>目前無法完成</strong><p>{error}</p><button type="button" className="text-button" onClick={() => setError("")}>關閉訊息</button></div>}

        {(scene || previewUrl) && (
          <section className="scene-card" aria-labelledby="scene-title">
            <div className="scene-heading">
              <div className="step-number" aria-hidden="true">02</div>
              <div className="scene-title-group">
                <p className="eyebrow">目前圖表</p>
                <h3 id="scene-title">{scene ? text(scene.title, previewName) : previewName}</h3>
                <div className="scene-tags">
                  <span className={`status-tag ${text(quality?.status)}`}>{scene ? qualityLabel(scene) : "等待解析"}</span>
                  {scene && <span className="mode-tag">{text(scene.input_mode) === "teacher_prepared" ? "教師核對模式" : "自動解析模式"}</span>}
                </div>
              </div>
              <button ref={clearTriggerRef} className="quiet-button" type="button" onClick={openClearDialog} aria-label="清除目前圖表與相關資料">清除圖表</button>
            </div>

            <div className="scene-content">
              <div className="image-pane">
                {previewUrl && <div className="graph-frame"><div className="graph-media"><Image src={previewUrl} alt="使用者選擇的座標圖原圖；解析框與證據標示可在下方展開查看。" width={number(record(scene?.image_size).width) || 880} height={number(record(scene?.image_size).height) || 722} unoptimized />{scene && <Overlay scene={scene} />}</div></div>}
                <p className="image-caption">{previewName}{scene && number(record(scene.image_size).width) ? ` · ${record(scene.image_size).width} × ${record(scene.image_size).height} 像素` : ""}</p>
              </div>
              {scene ? <SceneSummary scene={scene} onTeacher={() => { seedTeacher(scene); setTeacherOpen((open) => !open); setError(""); }} teacherOpen={teacherOpen} /> : <div className="summary-skeleton" aria-label="等待後端分析完成"><span/><span/><span/><span/></div>}
            </div>

            {scene && reasons.length > 0 && <div className="reason-list" aria-label="解析限制"><strong>需要留意</strong>{reasons.map((reason) => <span key={reason}>{reasonLabel(reason)}</span>)}</div>}

            {teacherOpen && scene && (
              <section className="teacher-panel" aria-labelledby="teacher-title">
                <div className="subsection-heading"><div><p className="eyebrow">教師備援</p><h3 id="teacher-title">核對圖框、刻度與線段</h3></div><button type="button" className="quiet-button" onClick={() => setTeacherOpen(false)}>收合核對表單</button></div>
                <p className="teacher-explainer">以下座標均以原圖左上角為 (0, 0) 的像素值填寫。校正後會重新驗證，並以新的教師核對場景保存；沒有填入的資訊不會自動補猜。</p>
                <form className="teacher-form" onSubmit={(event) => void submitTeacher(event)}>
                  <fieldset><legend>圖框像素位置</legend><div className="field-grid four-columns">{(["left", "top", "right", "bottom"] as const).map((key) => <label key={key}>{({ left: "左", top: "上", right: "右", bottom: "下" })[key]}<input inputMode="numeric" type="number" value={plotBox[key]} onChange={(event) => setPlotBox((box) => ({ ...box, [key]: event.target.value }))} required /></label>)}</div></fieldset>
                  <div className="tick-groups"><TickEditor title="x 軸刻度" rows={xTicks} axis="x" onChange={updateTick} /><TickEditor title="y 軸刻度" rows={yTicks} axis="y" onChange={updateTick} /></div>
                  <fieldset><legend>兩條直線端點（像素）</legend><p className="microcopy">每條線請提供不同 x 的兩個端點，並核對線名與實際顏色。</p>{lines.map((line, index) => <div className="line-editor" key={index}><div className="line-editor-title"><strong>線 {index === 0 ? "A" : "B"}</strong><label>顯示名稱<input maxLength={24} value={line.display_name} onChange={(event) => updateLine(index, "display_name", event.target.value)} required /></label><label>顏色<input type="color" value={line.color_hex} onChange={(event) => updateLine(index, "color_hex", event.target.value)} aria-label={`線 ${index === 0 ? "A" : "B"} 顏色`} /></label></div><div className="field-grid four-columns">{(["x1", "y1", "x2", "y2"] as const).map((key) => <label key={key}>{({ x1: "端點一 x", y1: "端點一 y", x2: "端點二 x", y2: "端點二 y" })[key]}<input type="number" step="any" inputMode="decimal" value={line[key]} onChange={(event) => updateLine(index, key, event.target.value)} required /></label>)}</div></div>)}</fieldset>
                  <label className="reason-field">核對原因<textarea maxLength={200} minLength={3} value={teacherReason} onChange={(event) => setTeacherReason(event.target.value)} placeholder="例如：原圖刻度辨識錯誤，依教師版教材重新核對。" required /></label>
                  <label className="confirm-field"><input type="checkbox" checked={confirmedTeacher} onChange={(event) => setConfirmedTeacher(event.target.checked)} />我已依原圖核對上述資料，並確認送出教師校正。</label>
                  <div className="teacher-actions"><p>此場景將標示為「教師核對模式」，不會列入自動解析結果。</p><button className="primary-button" type="submit" disabled={Boolean(busy) || !confirmedTeacher}>送出並重新驗證</button></div>
                </form>
              </section>
            )}

            {scene && (
              <section className="question-area" aria-labelledby="question-title">
                <div className="subsection-heading"><div><p className="eyebrow">圖表問答</p><h3 id="question-title">你想知道什麼？</h3></div><span className="microcopy">只回答支援的圖內問題</span></div>
                <div className="suggestions" aria-label="問題範例">
                  {["請概述這張圖。", "兩條線在哪裡相交？", "x = 2 時，線 A 的 y 是多少？"].map((suggestion) => <button key={suggestion} type="button" className="suggestion" onClick={() => setQuestion(suggestion)} disabled={Boolean(busy)}>{suggestion}<span aria-hidden="true">＋</span></button>)}
                </div>
                <form className="question-form" onSubmit={(event) => void submitQuestion(event)}>
                  <label htmlFor="question-input">輸入問題</label>
                  <div className="question-entry"><textarea id="question-input" value={question} onChange={(event) => setQuestion(event.target.value)} maxLength={280} rows={2} placeholder="例如：x 等於負 0.5 時，線 B 的 y 是多少？" aria-describedby="question-help" /><button className="primary-button" type="submit" disabled={Boolean(busy) || !question.trim()}><span aria-hidden="true">↗</span> 送出問題</button></div>
                  <p id="question-help" className="microcopy">可詢問圖形概述、線條、可見範圍內的 y 值或交點；超出範圍時會明確告知。</p>
                  {capabilities.intent_provider === true && <label className="provider-consent question-provider-consent"><input type="checkbox" checked={allowProviderForQuestion} onChange={(event) => setAllowProviderForQuestion(event.target.checked)} />我同意本次問題文字提供給管理者已設定的外部意圖服務；未勾選時由本機規則處理。</label>}
                </form>

              <AudioTools recording={recording} recordSeconds={recordSeconds} audioDraft={audioDraft} transcript={transcript} transcriptHints={transcriptHints} transcriptConfirmed={transcriptConfirmed} audioMessage={audioMessage} audioBusy={audioBusy} transcriptionCapability={text(capabilities.transcription, "unavailable")} onStart={() => void startRecording()} onStop={() => stopRecorder(false)} onCancel={cancelRecording} onConfirm={(checked) => setTranscriptConfirmed(checked)} onSend={() => void sendRecording()} onTranscript={setTranscript} onUseTranscript={useTranscript} />

                <div className="answer-list" aria-label="回答記錄">
                  {results.length === 0 ? <div className="answer-empty"><span aria-hidden="true">↳</span><div><strong>答案會顯示在這裡</strong><p>文字會保留在頁面上，不會只靠語音傳達。</p></div></div> : results.map((result, index) => {
                    const resultId = text(result.result_id, String(index));
                    return <AnswerCard key={resultId} result={result} speechCapability={text(capabilities.speech, "browser")} speechConsent={speechConsent[resultId] === true} onSpeechConsent={(checked) => setSpeechConsent((consent) => ({ ...consent, [resultId]: checked }))} onPlay={() => void playResult(result, speechConsent[resultId] === true)} onStop={stopAudio} playing={audioBusy === "playing"} />;
                  })}
                </div>
              </section>
            )}

            {scene && <section className="evidence-section" aria-labelledby="evidence-title"><div className="subsection-heading"><div><p className="eyebrow">可追查資料</p><h3 id="evidence-title">圖表證據與檢查</h3></div><button type="button" className="text-button" aria-expanded={expandedEvidence} aria-controls="evidence-content" onClick={() => setExpandedEvidence((open) => !open)}>{expandedEvidence ? "收合證據" : "展開證據"}</button></div><p className="evidence-intro">以下只呈現後端實際提供的來源、區域、刻度檢查與影像附件；沒有回傳的項目會標示未提供。</p>{expandedEvidence && <div id="evidence-content" className="evidence-content"><EvidenceView scene={scene} evidence={evidence} imageUrl={previewUrl} evidenceUrls={evidenceUrls} onToggle={toggleEvidence} /></div>}</section>}
          </section>
        )}

        <section className="guide-card" id="guide" aria-labelledby="guide-title"><div className="guide-mark" aria-hidden="true">?</div><div><p className="eyebrow">使用小提醒</p><h2 id="guide-title">圖表要清楚，答案才可靠。</h2><p>目前聚焦在完整、清晰的高中線性座標圖。若刻度或線條無法檢查，請換一張圖，或請教師使用核對模式；系統不會替看不清楚的數字補答案。</p></div><a href="#top" className="guide-link">回到工作台 <span aria-hidden="true">↑</span></a></section>
        <footer className="footer"><span>GraphVoice · 學生工作台</span><span>本機展示版 · 功能依實際後端能力顯示</span></footer>
      </main>

      <dialog className="confirm-dialog" ref={dialogRef} aria-labelledby="clear-title" onCancel={(event) => { event.preventDefault(); closeClearDialog(); }}>
        <div className="dialog-content"><p className="eyebrow">清除本次工作階段</p><h2 id="clear-title">要清除目前圖表嗎？</h2><p>場景、問答記錄、原圖與語音暫存會一併清除。這項操作無法復原。</p><div className="dialog-actions"><button type="button" className="quiet-button" onClick={() => closeClearDialog()}>保留圖表</button><button type="button" className="danger-button" onClick={() => void clearScene()}>清除所有資料</button></div></div>
      </dialog>
    </>
  );
}

function SceneSummary({ scene, onTeacher, teacherOpen }: { scene: Record<string, unknown>; onTeacher: () => void; teacherOpen: boolean }) {
  const { x, y } = axesOf(scene);
  const series = array(scene.series);
  const queries = asArray(scene.supported_queries).filter((query): query is string => typeof query === "string");
  return <div className="summary-pane">
    <div className="summary-title"><div><p className="eyebrow">解析概述</p><h4>{text(scene.title, "座標圖")}</h4></div><span className={`quality-mark ${text(record(scene.quality).status)}`}><i aria-hidden="true" />{qualityLabel(scene)}</span></div>
    <p className="summary-description">{describeScene(scene)}</p>
    <div className="axis-grid"><AxisSummary label="x 軸" axis={x} /><AxisSummary label="y 軸" axis={y} /></div>
    <div className="series-list"><h5>辨識到的線條 <span>{series.length} 條</span></h5>{series.length ? series.map((line, index) => <div className="series-row" key={text(line.id, String(index))}><span className="series-swatch" style={{ "--line-color": text(line.color_hex, "#167A70") } as React.CSSProperties} aria-hidden="true"/><div><strong>{text(line.display_name, `線 ${index === 0 ? "A" : "B"}`)}</strong><small>{text(line.name_status) === "confirmed" ? "名稱已確認" : "暫用名稱"} · x 可見範圍 {rangeLabel(asArray(line.visible_x_intervals)[0])}</small></div><span className="family-tag">直線</span></div>) : <p className="empty-inline">目前沒有通過檢查的線條資料。</p>}</div>
    <div className="supported"><h5>可詢問的內容</h5><div className="chip-list">{queries.length ? queries.map((query) => <span key={query}>{queryLabel(query)}</span>) : <span>後端尚未提供支援題型。</span>}</div></div>
    <button type="button" className="teacher-link" aria-expanded={teacherOpen} onClick={onTeacher}><span className="teacher-icon" aria-hidden="true">✎</span><span><strong>{teacherOpen ? "收合教師核對" : "開啟教師核對模式"}</strong><small>需由教師確認圖框、刻度與直線端點</small></span><span aria-hidden="true">→</span></button>
  </div>;
}

function AxisSummary({ label, axis }: { label: string; axis: Record<string, unknown> }) {
  const anchors = array(axis.anchors);
  const checks = array(axis.independent_checks);
  return <div className="axis-card"><span>{label}</span><strong>{text(axis.label, "名稱未確認")}{text(axis.unit) ? `（${text(axis.unit)}）` : ""}</strong><span>可見範圍 <b>{rangeLabel(axis.domain)}</b></span><small>線性狀態：{text(axis.scale) === "linear" ? "已檢查" : text(axis.scale) === "unsupported" ? "不支援" : "尚未確認"}</small><small>校準刻度 {anchors.length} 個 · 獨立檢查 {checks.length} 個</small></div>;
}

function queryLabel(query: string) {
  const labels: Record<string, string> = { overview: "圖形概述", list_series: "線條辨識", read_y: "指定 x 查 y", intersection: "可見交點" };
  return labels[query] || query;
}

function Overlay({ scene }: { scene: Record<string, unknown> }) {
  const size = record(scene.image_size);
  const width = number(size.width);
  const height = number(size.height);
  if (!width || !height) return null;
  const box = record(scene.plot_box_px);
  const lines = array(scene.evidence).filter((item) => item.bbox_px).map((item) => ({ item, box: record(item.bbox_px) }));
  return <svg className="evidence-overlay" viewBox={`0 0 ${width} ${height}`} role="img" aria-label="圖框與後端回傳的證據區域標示"><title>圖框及辨識證據區域</title>{number(box.right) !== undefined && <rect x={number(box.left)} y={number(box.top)} width={Number(box.right) - Number(box.left)} height={Number(box.bottom) - Number(box.top)} className="overlay-plot"/>}{lines.map(({ item, box: itemBox }) => <rect key={text(item.id)} x={number(itemBox.left)} y={number(itemBox.top)} width={Number(itemBox.right) - Number(itemBox.left)} height={Number(itemBox.bottom) - Number(itemBox.top)} className="overlay-evidence"/> )}</svg>;
}

function EvidenceView({ scene, evidence, imageUrl, evidenceUrls, onToggle }: { scene: Record<string, unknown>; evidence: Record<string, unknown>[]; imageUrl: string | undefined; evidenceUrls: Record<string, string>; onToggle: (item: Record<string, unknown>) => void }) {
  const { x, y } = axesOf(scene);
  const quality = record(scene.quality);
  const checks = record(quality.axis_checks);
  const imageWidth = number(record(scene.image_size).width) || 880;
  const imageHeight = number(record(scene.image_size).height) || 722;
  const fittedSeries = array(scene.series);
  const residuals = [x, y].flatMap((axis, index) => array(axis.independent_checks).map((item) => ({ axis: index === 0 ? "x" : "y", pixel: item.pixel, value: item.value, residual: item.residual, evidence_id: item.evidence_id })));
  return <>
    <div className="evidence-summary"><div><strong>品質結果</strong><span>{qualityLabel(scene)}</span></div><div><strong>設定版本</strong><span>{text(quality.config_version, "後端未提供")}</span></div><div><strong>校正檢查</strong><span>{Object.keys(checks).length ? `${Object.keys(checks).length} 項檢查資料` : "後端未提供檢查摘要"}</span></div></div>
    <section className="evidence-block"><h4>刻度與殘差</h4>{residuals.length ? <div className="table-scroll"><table><thead><tr><th scope="col">座標軸</th><th scope="col">像素位置</th><th scope="col">刻度值</th><th scope="col">殘差</th><th scope="col">證據編號</th></tr></thead><tbody>{residuals.map((item, index) => <tr key={`${item.axis}-${index}`}><th scope="row">{item.axis} 軸檢查點</th><td className="tabular-nums">{number(item.pixel) ?? "未提供"}</td><td className="tabular-nums">{number(item.value) ?? "未提供"}</td><td className="tabular-nums">{number(item.residual) ?? "未提供"}</td><td>{text(item.evidence_id, "未提供")}</td></tr>)}</tbody></table></div> : <p className="empty-inline">後端沒有回傳刻度殘差資料。</p>}</section>
    <section className="evidence-block"><h4>直線擬合檢查</h4>{fittedSeries.length ? <div className="table-scroll"><table><thead><tr><th scope="col">線條</th><th scope="col">有效抽樣點</th><th scope="col">擬合殘差（px）</th><th scope="col">誤差範圍（px）</th><th scope="col">品質狀態</th><th scope="col">證據編號</th></tr></thead><tbody>{fittedSeries.map((line, index) => <tr key={text(line.id, String(index))}><th scope="row">{text(line.display_name, `線 ${index === 0 ? "A" : "B"}`)}</th><td className="tabular-nums">{number(line.point_count) ?? "未提供"}</td><td className="tabular-nums">{number(line.fit_residual_px) ?? "未提供"}</td><td className="tabular-nums">{number(line.error_px) ?? "未提供"}</td><td>{text(line.quality_status, "未提供")}</td><td>{asArray(line.evidence_ids).filter((id): id is string => typeof id === "string").join("、") || "未提供"}</td></tr>)}</tbody></table></div> : <p className="empty-inline">後端沒有回傳直線擬合資料。</p>}</section>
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
          {url && <figure className="artifact-image"><Image src={url} alt={`${evidenceKind(text(item.kind))}影像證據，來源 ${text(item.source, "未提供")}`} width={imageWidth} height={imageHeight} unoptimized /><figcaption>後端提供的影像附件 · {artifactId}</figcaption></figure>}
        </li>;
      })}</ul> : <p className="empty-inline">後端尚未提供影像證據項目。</p>}
    </section>
  </>;
}

function evidenceKind(kind: string) {
  const labels: Record<string, string> = { plot_box: "圖框", ocr_tick: "OCR 刻度候選", legend: "圖例", mask: "色彩遮罩", sample_points: "抽樣點", fit: "擬合線", quality_check: "品質檢查" };
  return labels[kind] || kind || "證據";
}

function AnswerCard({ result, speechCapability, speechConsent, onSpeechConsent, onPlay, onStop, playing }: { result: Record<string, unknown>; speechCapability: string; speechConsent: boolean; onSpeechConsent: (checked: boolean) => void; onPlay: () => void; onStop: () => void; playing: boolean }) {
  const status = text(result.status);
  const values = record(result.values);
  const precision = record(result.precision);
  const sensitivity = asRecord(result.sensitivity);
  const ids = asArray(result.evidence_ids).filter((id): id is string => typeof id === "string");
  return <article className="answer-card" aria-labelledby={`answer-${text(result.result_id, "latest")}`}>
    <div className="answer-header"><span className={`answer-status status-${status}`}>{RESULT_LABELS[status] || "分析結果"}</span><span className="answer-source">{text(result.source_mode) === "teacher_prepared" ? "教師核對資料" : "自動解析資料"}</span></div>
    <p className="answer-question">你的問題：{text(result.question_text, text(record(result.intent).intent))}</p>
    <h4 id={`answer-${text(result.result_id, "latest")}`}>{text(result.display_text, "後端沒有提供文字答案。")}</h4>
    {(number(values.x) !== undefined || number(values.y) !== undefined) && <dl className="answer-values">{number(values.x) !== undefined && <div><dt>x</dt><dd className="tabular-nums">{formatNumeric(values.x, number(precision.x) ?? 6)}</dd></div>}{number(values.y) !== undefined && <div><dt>y</dt><dd className="tabular-nums">{formatNumeric(values.y, number(precision.y) ?? 6)}</dd></div>}{text(values.series_id) && <div><dt>線條</dt><dd>{text(values.series_id)}</dd></div>}</dl>}
    {sensitivity && <p className="sensitivity-note">敏感度範圍（依後端回傳）：x {rangeLabel(sensitivity.x_range)}；y {rangeLabel(sensitivity.y_range)}。此為像素／校準擾動範圍，不是統計信賴區間。</p>}
    {ids.length > 0 && <p className="answer-evidence">參照圖表證據：{ids.join("、")}</p>}
    {asArray(result.reason_codes).length > 0 && <p className="answer-reasons">{asArray(result.reason_codes).map((code) => typeof code === "string" ? reasonLabel(code) : "").filter(Boolean).join("；")}</p>}
    {speechCapability === "openai" && <label className="provider-consent speech-consent"><input type="checkbox" checked={speechConsent} onChange={(event) => onSpeechConsent(event.target.checked)} />我同意將答案文字傳送至 OpenAI 語音服務朗讀。未勾選時使用瀏覽器合成語音。</label>}
    <div className="answer-actions"><button type="button" className="quiet-button" onClick={playing ? onStop : onPlay} aria-label={playing ? "停止朗讀答案" : speechCapability === "system" ? "朗讀答案" : speechCapability === "openai" && speechConsent ? "使用已設定語音服務朗讀答案" : "使用本機瀏覽器語音朗讀答案"}>{playing ? "■ 停止朗讀" : speechCapability === "system" ? "▶ 朗讀答案" : speechCapability === "openai" && speechConsent ? "▶ 使用已設定語音服務" : "▶ 本機瀏覽器語音朗讀"}</button><span>語音不會自動播放；答案文字保留供閱讀。</span></div>
  </article>;
}

function AudioTools({ recording, recordSeconds, audioDraft, transcript, transcriptHints, transcriptConfirmed, audioMessage, audioBusy, transcriptionCapability, onStart, onStop, onCancel, onConfirm, onSend, onTranscript, onUseTranscript }: {
  recording: boolean; recordSeconds: number; audioDraft: Blob | undefined; transcript: string; transcriptHints: string[]; transcriptConfirmed: boolean; audioMessage: string; audioBusy: string;
  transcriptionCapability: string;
  onStart: () => void; onStop: () => void; onCancel: () => void; onConfirm: (checked: boolean) => void; onSend: () => void; onTranscript: (value: string) => void; onUseTranscript: () => void;
}) {
  const sourceDisclosure = transcriptionCapability === "openai"
    ? "目前語音轉寫能力標示為 OpenAI；勾選確認後，錄音會傳給該外部服務。"
    : transcriptionCapability === "local_whisper"
      ? "目前語音轉寫能力標示為本機 Whisper；錄音會送至本機分析服務。"
      : "目前沒有可用的語音轉寫服務；請直接使用文字輸入。";
  return <section className="audio-tools" aria-labelledby="audio-title"><div className="audio-heading"><div><h4 id="audio-title">語音輸入</h4><p>錄音需由你主動開始與確認；文字輸入一直可用。{sourceDisclosure}</p></div><span className="audio-clock" aria-live="off">{recording ? `${String(Math.floor(recordSeconds / 60)).padStart(2, "0")}:${String(recordSeconds % 60).padStart(2, "0")}` : "最長 00:30"}</span></div><div className="audio-controls">{!recording ? <><button type="button" className="quiet-button" onClick={onStart} disabled={Boolean(audioBusy) || transcriptionCapability === "unavailable"}>● 開始錄音</button>{audioBusy === "requesting-microphone" && <button type="button" className="text-button" onClick={onCancel}>取消麥克風請求</button>}</> : <><button type="button" className="quiet-button recording-button" onClick={onStop}>■ 停止錄音</button><button type="button" className="text-button" onClick={onCancel}>取消並清除錄音</button></>}</div>{audioDraft && <div className="transcript-confirm"><label><input type="checkbox" checked={transcriptConfirmed} onChange={(event) => onConfirm(event.target.checked)} />我已閱讀上方轉寫服務資訊，並確認將這段錄音送出轉成文字。</label><button type="button" className="text-button" onClick={onCancel}>丟棄錄音</button><button type="button" className="small-primary" disabled={!transcriptConfirmed || Boolean(audioBusy)} onClick={onSend}>{audioBusy === "transcribing" ? "轉寫中…" : "確認並轉成文字"}</button></div>}{transcript && <div className="transcript-panel"><label htmlFor="transcript-input">可編輯逐字稿</label><textarea id="transcript-input" rows={2} value={transcript} onChange={(event) => onTranscript(event.target.value)} /><p className="microcopy">請特別確認負號、小數與線名，再決定是否帶入問題欄。</p>{transcriptHints.length > 0 && <p className="transcript-hints">建議核對：{transcriptHints.join("、")}</p>}<button type="button" className="small-primary" onClick={onUseTranscript}>帶入問題欄，檢查後再送出</button></div>}{audioMessage && <p className="audio-message" role="status" aria-live="polite">{audioMessage}</p>}</section>;
}

function TickEditor({ title, rows, axis, onChange }: { title: string; rows: TickDraft[]; axis: "x" | "y"; onChange: (axis: "x" | "y", index: number, key: keyof TickDraft, value: string) => void }) {
  return <fieldset><legend>{title}</legend><p className="microcopy">像素位置與對應數值；至少兩個點，第三個可作獨立檢查。</p><div className="tick-table"><span>位置（px）</span><span>刻度數值</span>{rows.map((tick, index) => <div className="tick-row" key={index}><label className="visually-hidden" htmlFor={`${axis}-pixel-${index}`}>{title}第 {index + 1} 點像素位置</label><input id={`${axis}-pixel-${index}`} type="number" step="any" inputMode="decimal" value={tick.pixel} onChange={(event) => onChange(axis, index, "pixel", event.target.value)} /><label className="visually-hidden" htmlFor={`${axis}-value-${index}`}>{title}第 {index + 1} 點刻度數值</label><input id={`${axis}-value-${index}`} type="number" step="any" inputMode="decimal" value={tick.value} onChange={(event) => onChange(axis, index, "value", event.target.value)} /></div>)}</div></fieldset>;
}
