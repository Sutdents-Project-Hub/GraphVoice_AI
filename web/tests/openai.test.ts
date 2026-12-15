import { afterEach, describe, expect, it, vi } from "vitest";

const location = new URL("http://127.0.0.1:3215");
const secret = "offline-placeholder";

function mockLocalAPI() {
  vi.stubGlobal("window", { location, crypto: { randomUUID: () => "tab" } });
  const fetch = vi.fn(async (_url: string, options: RequestInit) => new Response("{}", {
    headers: options.method === "POST" ? {
      "X-GraphVoice-OpenAI-Remaining": "4", "X-GraphVoice-OpenAI-Result": "completed",
    } : {},
  }));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

describe("OpenAI settings transport", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
    vi.resetModules();
  });

  it("never forwards credentials to a remote API or redirects", async () => {
    const fetch = mockLocalAPI();
    vi.stubEnv("NEXT_PUBLIC_API_BASE_URL", "https://example.invalid");
    const api = await import("../lib/api");
    expect(api.canConfigureOpenAI()).toBe(false);
    await expect(api.configureOpenAI({ api_key: secret, budget: 1, model: "gpt-5.4" })).rejects.toThrow();
    expect(fetch).not.toHaveBeenCalled();
  });

  it("sends the credential once, isolates consent from voice and administration, and clears locally", async () => {
    const fetch = mockLocalAPI();
    const api = await import("../lib/api");
    const selection = { id: "chosen", feedback: vi.fn() };
    const file = new Blob(["offline"]);
    await api.configureOpenAI({ api_key: secret, budget: 5, model: "gpt-5.4-mini" });
    await api.createScene(file, "image.png", undefined, false, selection);
    await api.askScene("scene", "question", undefined, undefined, false, selection);
    await api.createScene(file, "image.png", undefined, true, selection);
    await api.askScene("scene", "question", undefined, undefined, true, selection);
    await api.askScene("scene", "question", undefined, undefined, true);
    await api.transcribe(file, "demo.wav");
    await api.synthesize("scene", "result");
    await api.clearOpenAI();
    expect(fetch).toHaveBeenCalledTimes(9);
    fetch.mock.calls.forEach(([url, options], i) => {
      const headers = new Headers(options.headers);
      expect(url).not.toContain(secret);
      expect(options.redirect).toBe("error");
      expect(options.cache).toBe("no-store");
      expect(headers.get("X-GraphVoice-Session")).toBe("tab");
      expect(headers.has("X-GraphVoice-Use-Provider")).toBe([3, 4, 5].includes(i));
      expect(headers.get("X-GraphVoice-OpenAI-Config")).toBe([3, 4].includes(i) ? "chosen" : null);
      expect(JSON.stringify([...headers])).not.toContain(secret);
      expect(String(options.body).includes(secret)).toBe(i === 0);
    });
    expect(selection.feedback).toHaveBeenCalledTimes(2);
    expect(selection.feedback).toHaveBeenCalledWith(4, "completed");
    expect(fetch.mock.calls[8][1]).toMatchObject({ method: "DELETE", keepalive: true });
  });
});
