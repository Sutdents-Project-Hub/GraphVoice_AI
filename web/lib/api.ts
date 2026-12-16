import { getSessionId } from "./session";
import { desktopWav } from "./desktop-audio";
import type { components } from "./openapi";

export type SceneResponse = components["schemas"]["SceneResponse"];
export type Scene = components["schemas"]["Scene"];
export type ExampleInfo = components["schemas"]["ExampleInfo"];
export type Result = components["schemas"]["Result"];
export type Comparison = components["schemas"]["Comparison"];
export type TracePoint = components["schemas"]["TracePoint"];
export type EvaluationSummary = components["schemas"]["EvaluationSummary"];
export type OpenAISettings = components["schemas"]["OpenAISettings"];
export type OpenAIStatus = components["schemas"]["OpenAIStatus"];
export type OpenAISelection = {
  id: string;
  feedback: (remaining: number, outcome: string) => void;
};
export type TeacherInput = components["schemas"]["TeacherInput"];

// The same production build can run beside Docker. Only the dedicated local
// demo origin uses the Mac backend, even when NEXT_PUBLIC_* was baked in.
const API_BASE = process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP === "1" ? "" : typeof window !== "undefined" && window.location.origin === "http://127.0.0.1:3216"
  ? "http://127.0.0.1:8101"
  : (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100").replace(/\/$/, "");

export class ApiError extends Error {
  readonly status: number;
  readonly code: string | undefined;
  readonly requestId: string | undefined;

  constructor(message: string, status: number, code?: string, requestId?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.requestId = requestId;
  }
}

type RequestOptions = {
  body?: BodyInit;
  json?: unknown;
  signal?: AbortSignal;
  method?: string;
  useProvider?: boolean;
  selection?: OpenAISelection;
  keepalive?: boolean;
};

async function request<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const headers = new Headers({ "X-GraphVoice-Session": getSessionId() });
  if (options.useProvider) headers.set("X-GraphVoice-Use-Provider", "true");
  const selection = options.useProvider ? options.selection : undefined;
  if (selection) headers.set("X-GraphVoice-OpenAI-Config", selection.id);
  let body = options.body;
  if (options.json !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(options.json);
  }

  const response = await fetch(`${API_BASE}${path}`, {
    method: options.method || "GET",
    headers,
    body,
    signal: options.signal,
    cache: "no-store",
    redirect: "error",
    keepalive: options.keepalive,
  });

  if (!response.ok) {
    const envelope: unknown = await response.json().catch(() => undefined);
    const root = asRecord(envelope);
    const error = asRecord(root?.error);
    const code = typeof error?.code === "string" ? error.code : undefined;
    const requestId = typeof error?.request_id === "string" ? error.request_id : undefined;
    const message = typeof error?.message === "string" ? error.message : statusMessage(response.status);
    throw new ApiError(message, response.status, code, requestId);
  }
  if (selection) {
    const remaining = response.headers.get("X-GraphVoice-OpenAI-Remaining");
    const outcome = response.headers.get("X-GraphVoice-OpenAI-Result");
    selection.feedback(Number(remaining), outcome ?? "inactive");
  }
  return response as unknown as T;
}

export function asRecord(value: unknown): Record<string, unknown> | undefined {
  return value !== null && typeof value === "object" && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

export function asArray(value: unknown): unknown[] {
  return Array.isArray(value) ? value : [];
}

export async function getExamples(signal?: AbortSignal): Promise<ExampleInfo[]> {
  const response = await request<Response>("/v1/examples", { signal });
  return (await response.json()) as ExampleInfo[];
}

export async function getCapabilities(signal?: AbortSignal): Promise<components["schemas"]["Capabilities"]> {
  const response = await request<Response>("/v1/capabilities", { signal });
  return response.json();
}

export function canConfigureOpenAI(): boolean {
  if (typeof window === "undefined") return false;
  const api = new URL(API_BASE || "/", window.location.origin);
  return [api, window.location].every(({ protocol, hostname }) =>
    protocol === "http:" && (hostname === "127.0.0.1" || hostname === "localhost")
  ) && !api.username && !api.password && !api.search && !api.hash;
}

export async function configureOpenAI(settings: OpenAISettings): Promise<OpenAIStatus> {
  if (!canConfigureOpenAI()) throw new Error("需要本機工作台");
  const response = await request<Response>("/v1/session/openai", {
    method: "POST", json: settings, signal: AbortSignal.timeout(5000),
  });
  return response.json();
}

export async function clearOpenAI(): Promise<void> {
  if (!canConfigureOpenAI()) throw new Error("需要本機工作台");
  await request<Response>("/v1/session/openai", {
    method: "DELETE", keepalive: true, signal: AbortSignal.timeout(5000),
  });
}

export async function getEvaluationSummary(signal?: AbortSignal): Promise<EvaluationSummary> {
  const response = await request<Response>("/v1/evaluation-summary", { signal });
  return response.json();
}

export async function health(signal?: AbortSignal): Promise<void> {
  await request<Response>("/healthz", { signal });
}

export async function fetchExample(id: string, signal?: AbortSignal): Promise<Blob> {
  const response = await request<Response>(`/v1/examples/${encodeURIComponent(id)}`, { signal });
  return response.blob();
}

export async function createScene(file: File | Blob, filename: string, signal?: AbortSignal, useProvider = false, selection?: OpenAISelection): Promise<SceneResponse> {
  const form = new FormData();
  form.append("image", file, filename);
  const response = await request<Response>("/v1/scenes", { method: "POST", body: form, signal, useProvider, selection });
  return response.json();
}

export async function readScene(id: string, signal?: AbortSignal): Promise<unknown> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}`, { signal });
  return response.json();
}

export async function readTrace(id: string, signal: AbortSignal): Promise<TracePoint[]> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}/trace`, { signal });
  return response.json();
}

export async function askScene(id: string, text: string, previousResultId: string | undefined, signal?: AbortSignal, useProvider = false, selection?: OpenAISelection): Promise<Result> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}/questions`, {
    method: "POST",
    json: { text, ...(previousResultId ? { previous_result_id: previousResultId } : {}) },
    signal,
    useProvider,
    selection,
  });
  return response.json();
}

export async function correctScene(id: string, payload: TeacherInput, signal?: AbortSignal): Promise<SceneResponse> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}/corrections`, {
    method: "POST",
    json: payload,
    signal,
  });
  return response.json();
}

export async function transcribe(blob: Blob, filename: string, signal?: AbortSignal): Promise<components["schemas"]["Transcript"]> {
  if (process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP === "1") {
    try {
      blob = await desktopWav(blob);
      filename = "recording.wav";
    } catch (error) {
      throw new ApiError(error instanceof Error ? error.message : "錄音轉換失敗，請改用文字。", 422);
    }
  }
  const form = new FormData();
  form.append("audio", blob, filename);
  const response = await request<Response>("/v1/transcriptions", { method: "POST", body: form, signal });
  return response.json();
}

export async function synthesize(sceneId: string, resultId: string, signal?: AbortSignal, useProvider = false): Promise<Blob> {
  const response = await request<Response>("/v1/speech", {
    method: "POST",
    json: { scene_id: sceneId, result_id: resultId },
    signal,
    useProvider,
  });
  return response.blob();
}

export async function readEvidence(sceneId: string, evidenceId: string, signal?: AbortSignal): Promise<Blob> {
  const response = await request<Response>(
    `/v1/scenes/${encodeURIComponent(sceneId)}/evidence/${encodeURIComponent(evidenceId)}`,
    { signal },
  );
  return response.blob();
}

export async function deleteScene(id: string, signal?: AbortSignal): Promise<void> {
  await request<Response>(`/v1/scenes/${encodeURIComponent(id)}`, { method: "DELETE", signal });
}

function statusMessage(status: number): string {
  if (status === 400) return "送出的內容格式不正確，請檢查後再試。";
  if (status === 404) return "這個場景不存在或已逾時，請重新選擇圖表。";
  if (status === 413) return "檔案超過服務可接受的大小，請縮小圖片後再試。";
  if (status === 415) return "目前只接受 PNG 或 JPEG 圖片。";
  if (status === 422) return "資料未通過格式檢查，請確認欄位內容。";
  if (status === 429) return "目前請求較多，稍後再試。";
  if (status >= 500) return "本機分析服務暫時無法完成，請確認服務狀態後重試。";
  return `服務回應 ${status}，請稍後再試。`;
}

export type DesktopPlatform = components["schemas"]["Capabilities"]["platform"];

export async function installDesktopVoice(): Promise<
  import("./openapi").paths["/v1/desktop/voice/install"]["post"]["responses"][200]["content"]["application/json"]
> {
  const response = await fetch("/v1/desktop/voice/install", {
    method: "POST", headers: { "X-GraphVoice-Voice": "1" }, mode: "same-origin", redirect: "error",
  });
  if (!response.ok) {
    const body = await response.json();
    throw new ApiError("系統語音設定失敗", response.status, body.error?.code);
  }
  return response.json();
}
