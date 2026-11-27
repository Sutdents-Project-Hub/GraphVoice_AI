import { afterEach, describe, expect, it, vi } from "vitest";

describe("tab session identity", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
    vi.resetModules();
  });

  it("uses one crypto UUID for requests in the same loaded tab", async () => {
    const randomUUID = vi.fn(() => "tab-session-uuid");
    vi.stubGlobal("window", { crypto: { randomUUID } });
    const { getSessionId } = await import("../lib/session");

    expect(getSessionId()).toBe("tab-session-uuid");
    expect(getSessionId()).toBe("tab-session-uuid");
    expect(randomUUID).toHaveBeenCalledTimes(1);
  });

  it("creates a fresh UUID when a separate tab runtime loads the module", async () => {
    const randomUUID = vi.fn().mockReturnValueOnce("first-tab").mockReturnValueOnce("second-tab");
    vi.stubGlobal("window", { crypto: { randomUUID } });
    const firstTab = await import("../lib/session");
    expect(firstTab.getSessionId()).toBe("first-tab");

    vi.resetModules();
    const secondTab = await import("../lib/session");
    expect(secondTab.getSessionId()).toBe("second-tab");
    expect(randomUUID).toHaveBeenCalledTimes(2);
  });
});
