import { afterEach, describe, expect, it, vi } from "vitest";
import { desktopWav } from "../lib/desktop-audio";

const recording = new Blob(["recording"], { type: "audio/webm;codecs=opus" });

function decoder(channels: Float32Array[], sampleRate = 16000) {
  const decodeAudioData = vi.fn().mockResolvedValue({
    sampleRate,
    length: channels[0].length,
    numberOfChannels: channels.length,
    getChannelData: (index: number) => channels[index],
  });
  const context = vi.fn(() => ({ decodeAudioData }));
  vi.stubGlobal("OfflineAudioContext", context);
  return { context, decodeAudioData };
}

describe("desktop recording conversion", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("requests 16 kHz decoding and mixes channels to signed little-endian PCM16", async () => {
    const { context, decodeAudioData } = decoder([
      Float32Array.of(-2, -1, 1, 0, 2),
      Float32Array.of(-1, 0, -1, 1, 1),
    ]);
    const wav = await desktopWav(recording);
    expect(context).toHaveBeenCalledWith(1, 1, 16000);
    expect(decodeAudioData).toHaveBeenCalledWith(await recording.arrayBuffer());
    expect(wav.type).toBe("audio/wav");
    const bytes = Buffer.from(await wav.arrayBuffer());
    expect(bytes.length).toBe(54);
    expect(bytes.toString("ascii", 0, 4)).toBe("RIFF");
    expect(bytes.readUInt32LE(4)).toBe(46);
    expect(bytes.toString("ascii", 8, 16)).toBe("WAVEfmt ");
    expect(bytes.readUInt32LE(16)).toBe(16);
    expect(bytes.readUInt16LE(20)).toBe(1);
    expect(bytes.readUInt16LE(22)).toBe(1);
    expect(bytes.readUInt32LE(24)).toBe(16000);
    expect(bytes.readUInt32LE(28)).toBe(32000);
    expect(bytes.readUInt16LE(32)).toBe(2);
    expect(bytes.readUInt16LE(34)).toBe(16);
    expect(bytes.toString("ascii", 36, 40)).toBe("data");
    expect(bytes.readUInt32LE(40)).toBe(10);
    expect([44, 46, 48, 50, 52].map((offset) => bytes.readInt16LE(offset)))
      .toEqual([-32768, -16384, 0, 16384, 32767]);
  });

  it("accepts 30 seconds and rejects even one extra sample", async () => {
    decoder([new Float32Array(480000)]);
    expect((await desktopWav(recording)).size).toBe(960044);
    decoder([new Float32Array(480001)]);
    await expect(desktopWav(recording)).rejects.toThrow("30 秒");
  });

  it("rejects empty and oversized input before decoding", async () => {
    const { context } = decoder([Float32Array.of(0)]);
    await expect(desktopWav(new Blob())).rejects.toThrow("錄音為空");
    await expect(desktopWav(new Blob([new ArrayBuffer(8 * 1024 * 1024 + 1)]))).rejects.toThrow("過大");
    expect(context).not.toHaveBeenCalled();
  });

  it("reports decode failures, empty audio and unexpected sample rates", async () => {
    const { decodeAudioData } = decoder([new Float32Array(0)]);
    decodeAudioData.mockRejectedValueOnce(new Error("bad codec"));
    await expect(desktopWav(recording)).rejects.toThrow("無法解碼");
    await expect(desktopWav(recording)).rejects.toThrow("格式不符");
    decoder([Float32Array.of(0)], 48000);
    await expect(desktopWav(recording)).rejects.toThrow("格式不符");
  });
});
