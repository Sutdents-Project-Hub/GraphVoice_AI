export type Voice = {
  /** Call from a click or key press; browsers block audio before that. */
  unlock(): void;
  tone(hz: number, pan: number): void;
  /** Stands in for the raised lines on a flat screen: a low hum on the first, a higher one on the second. */
  hum(on: boolean[]): void;
  /** Replaces whatever is playing. Resolves to false when no local Chinese voice can speak. */
  say(text: string): Promise<boolean>;
  stop(): void;
};

const VOICE_WAIT_MS = 3000;
const clamp = (value: number, low: number, high: number) => Math.max(low, Math.min(high, value));

export function createVoice(): Voice {
  let context: AudioContext | undefined;
  let hums: GainNode[] = [];
  const synth = typeof window !== "undefined" && "speechSynthesis" in window ? window.speechSynthesis : undefined;
  // Only voices that run on this device, same rule as the workbench.
  // Chrome fills the voice list about a second after the first request, so ask up front and wait for it.
  const ready = new Promise<void>(resolve => {
    if (!synth || synth.getVoices().length) return resolve();
    synth.addEventListener("voiceschanged", () => resolve(), { once: true });
    window.setTimeout(resolve, VOICE_WAIT_MS);
  });
  let latest = 0;
  const chinese = () => synth?.getVoices().find(voice => voice.localService && /^zh[-_](TW|Hant)/i.test(voice.lang));
  return {
    unlock() {
      context ??= new AudioContext();
      void context.resume();
    },
    tone(hz, pan) {
      if (!context) return;
      const start = context.currentTime;
      const oscillator = context.createOscillator();
      const gain = context.createGain();
      const side = context.createStereoPanner();
      oscillator.type = "triangle";
      oscillator.frequency.value = clamp(hz, 120, 1600);
      side.pan.value = clamp(pan, -1, 1);
      gain.gain.setValueAtTime(0, start);
      // The coach sends one tone per turn; three pulses make it hard to miss.
      for (const at of [0, 0.24, 0.48]) {
        gain.gain.setValueAtTime(0.001, start + at);
        gain.gain.linearRampToValueAtTime(0.16, start + at + 0.015);
        gain.gain.exponentialRampToValueAtTime(0.001, start + at + 0.18);
      }
      oscillator.connect(gain).connect(side).connect(context.destination);
      oscillator.start(start);
      oscillator.stop(start + 0.68);
    },
    hum(on) {
      if (!context || (!hums.length && !on.some(Boolean))) return;
      const { currentTime, destination } = context;
      if (!hums.length) hums = [196, 392].map((hz, index) => {
        const oscillator = context!.createOscillator(), gain = context!.createGain();
        oscillator.type = index ? "triangle" : "sine";
        oscillator.frequency.value = hz;
        gain.gain.value = 0;
        oscillator.connect(gain).connect(destination);
        oscillator.start();
        return gain;
      });
      hums.forEach((gain, index) => gain.gain.setTargetAtTime(on[index] ? [0.09, 0.05][index] : 0, currentTime, 0.03));
    },
    async say(text) {
      const turn = ++latest;
      await ready;
      if (turn !== latest) return true;
      const voice = chinese();
      if (!synth || !voice) return false;
      synth.cancel();
      const line = new SpeechSynthesisUtterance(text);
      line.voice = voice;
      line.lang = voice.lang;
      line.rate = 1.05;
      synth.speak(line);
      return true;
    },
    stop() {
      latest += 1;
      synth?.cancel();
      this.hum([]);
    },
  };
}
