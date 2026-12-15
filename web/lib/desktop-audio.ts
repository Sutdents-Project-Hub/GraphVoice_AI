const sampleRate = 16_000;
const maxFrames = sampleRate * 30;

/** Convert a confirmed MediaRecorder clip locally, without opening an audio device. */
export async function desktopWav(blob: Blob): Promise<Blob> {
  if (!blob.size || blob.size > 8 * 1024 * 1024) {
    throw new Error("錄音為空或檔案過大，請重新錄音。");
  }

  let audio: AudioBuffer;
  try {
    // decodeAudioData resamples to the context rate but preserves source channels.
    const context = new OfflineAudioContext(1, 1, sampleRate);
    audio = await context.decodeAudioData(await blob.arrayBuffer());
  } catch {
    throw new Error("無法解碼錄音，請重新錄音或改用文字輸入。");
  }
  if (audio.sampleRate !== sampleRate || !audio.numberOfChannels || !audio.length) {
    throw new Error("錄音格式不符，請重新錄音或改用文字輸入。");
  }
  if (audio.length > maxFrames) {
    throw new Error("錄音超過 30 秒，請縮短後重新錄音。");
  }

  const dataBytes = audio.length * 2;
  const bytes = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(bytes);
  const tag = (offset: number, value: string) => {
    for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
  };
  tag(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  tag(8, "WAVEfmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  tag(36, "data");
  view.setUint32(40, dataBytes, true);

  const channels = Array.from({ length: audio.numberOfChannels }, (_, i) => audio.getChannelData(i));
  for (let frame = 0; frame < audio.length; frame++) {
    let sum = 0;
    for (const channel of channels) sum += channel[frame];
    const mono = Math.max(-1, Math.min(1, sum / channels.length));
    view.setInt16(44 + frame * 2, Math.round(mono * (mono < 0 ? 32768 : 32767)), true);
  }
  return new Blob([bytes], { type: "audio/wav" });
}
