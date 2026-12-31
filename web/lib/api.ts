import { getSessionId } from "./session";
import { desktopWav } from "./desktop-audio";
import type { Lesson } from "./lesson";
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

const desktop = process.env.NEXT_PUBLIC_GRAPHVOICE_DESKTOP === "1";
const local = process.env.NEXT_PUBLIC_GRAPHVOICE_MODE !== "hosted" &&
  typeof window !== "undefined" && window.location.protocol === "http:" &&
  ["localhost", "127.0.0.1"].includes(window.location.hostname);
export const hosted = !desktop && !local;
const API_BASE = desktop ? "" : hosted ? "/api"
  : window.location.origin === "http://127.0.0.1:3216" ? "http://127.0.0.1:8101"
  : (process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8100").replace(/\/$/, "");

type TabScene = {
  token: string;
  image: Blob;
  masks: Record<string, string>;
  results: Map<string, string>;
};
const scenes = new Map<string, TabScene>();

function tabScene(id: string): TabScene {
  const scene = scenes.get(id);
  if (!scene) throw new ApiError(statusMessage(404), 404, "EXPIRED_SCENE");
  return scene;
}

async function remember(response: Response, image: Blob, signal?: AbortSignal): Promise<SceneResponse> {
  const { scene, request_id, scene_token, masks } = await response.json() as SceneResponse & {
    scene_token: string;
    masks: Record<string, string>;
  };
  signal?.throwIfAborted();
  if (!scene.scene_id || !scene_token) throw new ApiError("場景資料不完整，請重新上傳。", 502);
  scenes.set(scene.scene_id, { token: scene_token, masks, image, results: new Map() });
  return { scene, request_id };
}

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
  if (!hosted && options.useProvider) headers.set("X-GraphVoice-Use-Provider", "true");
  const selection = !hosted && options.useProvider ? options.selection : undefined;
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
    ...(hosted ? { mode: "same-origin", credentials: "same-origin" } as const : {}),
    redirect: "error",
    keepalive: options.keepalive,
  });

  if (!response.ok) {
    if (hosted && response.status === 401) scenes.clear();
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

export async function unlock(password: string): Promise<void> {
  // The loopback API has no password endpoint. Never forward a password to it.
  if (!hosted) throw new ApiError("本機工作台不使用網站密碼，請直接開啟首頁。", 404, "LOCAL_ONLY");
  await request<Response>("/unlock", { method: "POST", json: { password } });
  scenes.clear();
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
  if (hosted || typeof window === "undefined") return false;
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

// Keep the original bytes whenever possible. Large charts are scaled uniformly
// on a white canvas so the returned pixel coordinates match the uploaded copy.
async function fitUpload(file: Blob, signal?: AbortSignal): Promise<Blob> {
  const target = 3_900_000;
  const prefix = new Uint8Array(await file.slice(0, 8).arrayBuffer());
  if (!(prefix[0] === 255 && prefix[1] === 216) &&
      ![137, 80, 78, 71, 13, 10, 26, 10].every((byte, i) => prefix[i] === byte)) {
    throw new ApiError(statusMessage(415), 415);
  }
  const bitmap = await createImageBitmap(file).catch(() => { throw new ApiError(statusMessage(415), 415); });
  try {
    const { width, height } = bitmap;
    let scale = Math.min(1, 4096 / Math.max(width, height), Math.sqrt(12_000_000 / (width * height)));
    if (scale === 1 && file.size <= target) return file;
    const canvas = document.createElement("canvas");
    const context = canvas.getContext("2d");
    if (!context) throw new ApiError(statusMessage(413), 413);
    for (const quality of [0.96, 0.91, 0.86, 0.81]) {
      signal?.throwIfAborted();
      canvas.width = Math.max(1, Math.floor(width * scale));
      canvas.height = Math.max(1, Math.floor(height * scale));
      context.fillStyle = "white";
      context.fillRect(0, 0, canvas.width, canvas.height);
      context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
      // Thin ticks and minus signs can disappear after JPEG quantization.
      if (quality === 0.96) {
        const png = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/png"));
        if (png && png.size <= target) return png;
      }
      const output = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, "image/jpeg", quality));
      if (output && output.size <= target) return output;
      scale *= 0.8;
    }
    throw new ApiError(statusMessage(413), 413);
  } finally {
    bitmap.close();
  }
}

export async function createScene(file: File | Blob, filename: string, signal?: AbortSignal, useProvider = false, selection?: OpenAISelection): Promise<SceneResponse> {
  const form = new FormData();
  if (hosted) file = await fitUpload(file, signal);
  form.append("image", file, filename);
  const response = await request<Response>("/v1/scenes", { method: "POST", body: form, signal, useProvider, selection });
  return hosted ? remember(response, file, signal) : response.json();
}

export type TouchProblem = {
  code: string;
  message: string;
  /** Missing when the doubt is about the whole picture. */
  box?: { left: number; top: number; right: number; bottom: number };
};
export type TouchReading = {
  status: "ready" | "needs_teacher";
  lesson?: Lesson;
  sheet_svg?: string;
  problems: TouchProblem[];
};

/** Also returns the picture that was sent, because problem boxes are in its pixels. */
export async function readTouchImage(file: File, signal?: AbortSignal): Promise<{ reading: TouchReading; image: Blob }> {
  const image = hosted ? await fitUpload(file, signal) : file;
  const form = new FormData();
  form.append("image", image, file.name);
  const response = await request<Response>("/v1/touch/read", { method: "POST", body: form, signal });
  return { reading: await response.json(), image };
}

/** Two ropes laid on a marked board. The axes come from the sheet under them. */
export async function readTouchBoard(file: File, axes: Pick<Lesson, "x" | "y">, signal?: AbortSignal): Promise<{ lesson: Lesson; spoken_summary: string }> {
  const form = new FormData();
  form.append("image", hosted ? await fitUpload(file, signal) : file, file.name);
  form.append("x_axis", JSON.stringify(axes.x));
  form.append("y_axis", JSON.stringify(axes.y));
  const response = await request<Response>("/v1/touch/board", { method: "POST", body: form, signal });
  return response.json();
}

export async function readScene(id: string, signal?: AbortSignal): Promise<unknown> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}`, {
    signal,
    ...(hosted ? { method: "POST", json: { scene_token: tabScene(id).token } } : {}),
  });
  return response.json();
}

export async function readTrace(id: string, signal: AbortSignal): Promise<TracePoint[]> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}/trace`, {
    signal,
    ...(hosted ? { method: "POST", json: { scene_token: tabScene(id).token } } : {}),
  });
  return response.json();
}

export async function askScene(id: string, text: string, previousResultId: string | undefined, signal?: AbortSignal, useProvider = false, selection?: OpenAISelection): Promise<Result> {
  const state = hosted ? tabScene(id) : undefined;
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}/questions`, {
    method: "POST",
    json: {
      text,
      scene_token: state?.token,
      ...(previousResultId ? {
        previous_result_id: previousResultId, result_token: state?.results.get(previousResultId),
      } : {}),
    },
    signal,
    useProvider,
    selection,
  });
  if (!state) return response.json();
  const { result, result_token } = await response.json() as { result: Result; result_token: string };
  signal?.throwIfAborted();
  if (!result.result_id || !result_token) throw new ApiError("回答資料不完整，請重新提問。", 502);
  state.results.set(result.result_id, result_token);
  if (state.results.size > 30) state.results.delete(state.results.keys().next().value!);
  return result;
}

export async function correctScene(id: string, payload: TeacherInput, signal?: AbortSignal): Promise<SceneResponse> {
  const response = await request<Response>(`/v1/scenes/${encodeURIComponent(id)}/corrections`, {
    method: "POST",
    json: hosted ? { scene_token: tabScene(id).token, correction: payload } : payload,
    signal,
  });
  if (!hosted) return response.json();
  const next = await remember(response, tabScene(id).image, signal);
  scenes.delete(id);
  return next;
}

export async function transcribe(blob: Blob, filename: string, signal?: AbortSignal, lineNames: string[] = []): Promise<components["schemas"]["Transcript"]> {
  if (desktop || hosted) {
    try {
      blob = await desktopWav(blob);
      filename = "recording.wav";
    } catch (error) {
      throw new ApiError(error instanceof Error ? error.message : "錄音轉換失敗，請改用文字。", 422);
    }
  }
  const form = new FormData();
  form.append("audio", blob, filename);
  for (const name of lineNames.slice(0, 2)) form.append("line_names", name.slice(0, 200));
  const response = await request<Response>("/v1/transcriptions", { method: "POST", body: form, signal });
  return response.json();
}

export async function synthesize(sceneId: string, resultId: string, signal?: AbortSignal, useProvider = false): Promise<Blob> {
  const response = await request<Response>("/v1/speech", {
    method: "POST",
    json: {
      scene_id: sceneId, result_id: resultId,
      ...(hosted ? {
        scene_token: tabScene(sceneId).token, result_token: tabScene(sceneId).results.get(resultId),
      } : {}),
    },
    signal,
    useProvider,
  });
  return response.blob();
}

export async function readEvidence(sceneId: string, evidenceId: string, signal?: AbortSignal): Promise<Blob> {
  if (hosted) {
    await readScene(sceneId, signal);
    const state = tabScene(sceneId);
    if (evidenceId === "image") return state.image;
    const mask = state.masks[evidenceId];
    if (typeof mask !== "string") throw new ApiError(statusMessage(404), 404);
    return new Blob([Uint8Array.from(atob(mask), ch => ch.charCodeAt(0))], { type: "image/png" });
  }
  const response = await request<Response>(
    `/v1/scenes/${encodeURIComponent(sceneId)}/evidence/${encodeURIComponent(evidenceId)}`,
    { signal },
  );
  return response.blob();
}

export async function deleteScene(id: string, signal?: AbortSignal): Promise<void> {
  const state = scenes.get(id);
  if (hosted && !state) return;
  scenes.delete(id);
  await request<Response>(`/v1/scenes/${encodeURIComponent(id)}`, {
    method: "DELETE", signal, json: state ? { scene_token: state.token } : undefined,
  });
}

function statusMessage(status: number): string {
  if (status === 400) return "送出的內容格式不正確，請檢查後再試。";
  if (status === 401) return "請重新輸入網站密碼。";
  if (status === 403) return "無法通過驗證。";
  if (status === 404) return "這個場景不存在或已逾時，請重新選擇圖表。";
  if (status === 413) return "檔案超過服務可接受的大小，請縮小圖片後再試。";
  if (status === 415) return "目前只接受 PNG 或 JPEG 圖片。";
  if (status === 422) return "資料未通過格式檢查，請確認欄位內容。";
  if (status === 429) return "目前請求較多，稍後再試。";
  if (status >= 500) return "分析服務暫時無法完成，請確認服務狀態後重試。";
  return `服務回應 ${status}，請稍後再試。`;
}

export type DesktopPlatform = components["schemas"]["Capabilities"]["platform"];

export async function installDesktopVoice(): Promise<
  import("./openapi").paths["/v1/desktop/voice/install"]["post"]["responses"][200]["content"]["application/json"]
> {
  if (hosted) throw new ApiError("此操作只限桌面版。", 404);
  const response = await fetch("/v1/desktop/voice/install", {
    method: "POST", headers: { "X-GraphVoice-Voice": "1" }, mode: "same-origin", redirect: "error",
  });
  if (!response.ok) {
    const body = await response.json();
    throw new ApiError("系統語音設定失敗", response.status, body.error?.code);
  }
  return response.json();
}
