"""Original background music and UI sound effects, synthesised with NumPy (no samples, no services).

Music: 96 BPM, F major, I-V6-vi-IV (Fmaj7, C/E, Dm7, Bbmaj7), electric-piano comping, a plucked
arpeggio motif, warm pad, round bass and light percussion. Sections follow the film's chapters and
the bed is ducked under every voice clip. Output: 44.1 kHz stereo WAV in film/assets/audio/.
Usage: backend/.venv/bin/python video/tools/make_audio.py
"""

import json
import wave
from pathlib import Path

import numpy as np

from plan import FILM, to_film

SR = 44100
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "film" / "assets" / "audio"
EVENTS = json.loads((ROOT / "capture" / "events.json").read_text())
rng = np.random.default_rng(20261201)

BPM = 96
BEAT = 60 / BPM
BAR = 4 * BEAT


def midi(n: float) -> float:
    return 440.0 * 2 ** ((n - 69) / 12)


# chord tones (MIDI): bass root, voicing
CHORDS = [
    (41, [57, 60, 64, 69]),  # Fmaj7: A3 C4 E4 A4
    (40, [55, 60, 64, 67]),  # C/E
    (38, [57, 60, 62, 65]),  # Dm7
    (34, [58, 62, 65, 69]),  # Bbmaj7
]
ARP = [0, 2, 3, 2, 1, 2, 3, 1]  # index into voicing, eighth notes


def env(n: int, a: float, d: float, s: float, r: float, hold: float) -> np.ndarray:
    t = np.arange(n) / SR
    e = np.where(t < a, t / max(a, 1e-4), s + (1 - s) * np.exp(-(t - a) / max(d, 1e-4)))
    e = np.where(t > hold, e * np.exp(-(t - hold) / max(r, 1e-4)), e)
    return e


def ep(freq: float, dur: float, vel: float) -> np.ndarray:
    n = int((dur + 0.8) * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.28 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t * 3)
    tone += 0.08 * np.sin(2 * np.pi * 3 * freq * t) * np.exp(-t * 6)
    trem = 1 + 0.06 * np.sin(2 * np.pi * 4.5 * t)
    return vel * tone * trem * env(n, 0.006, 0.9, 0.35, 0.25, dur)


def pluck(freq: float, vel: float) -> np.ndarray:
    n = int(0.9 * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * 4 * freq * t) * np.exp(-t * 18)
    return vel * tone * np.exp(-t * 5.5) * np.minimum(1, t / 0.002)


def pad(freqs: list[float], dur: float, vel: float) -> np.ndarray:
    n = int((dur + 1.0) * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for f in freqs:
        for detune in (-0.12, 0.0, 0.12):
            ff = f * 2 ** (detune / 12)
            saw = 2 * ((ff * t) % 1) - 1
            out += saw
    # one-pole low-pass
    a = np.exp(-2 * np.pi * 900 / SR)
    y = np.zeros(n)
    acc = 0.0
    for i in range(n):
        acc = (1 - a) * out[i] + a * acc
        y[i] = acc
    return vel * y / (3 * len(freqs)) * env(n, 0.6, 1.0, 0.85, 0.7, dur)


def bass(freq: float, dur: float, vel: float) -> np.ndarray:
    n = int((dur + 0.3) * SR)
    t = np.arange(n) / SR
    tone = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * 2 * freq * t) + 0.12 * np.sin(2 * np.pi * 3 * freq * t)
    return vel * tone * env(n, 0.008, 0.35, 0.6, 0.08, dur)


def kick(vel: float) -> np.ndarray:
    n = int(0.32 * SR)
    t = np.arange(n) / SR
    f = 48 + 70 * np.exp(-t * 28)
    phase = 2 * np.pi * np.cumsum(f) / SR
    return vel * np.sin(phase) * np.exp(-t * 11)


def bandnoise(dur: float, lo: float, hi: float) -> np.ndarray:
    n = int(dur * SR)
    spec = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, 1 / SR)
    spec[(freqs < lo) | (freqs > hi)] = 0
    x = np.fft.irfft(spec, n)
    return x / (np.abs(x).max() + 1e-9)


def clap(vel: float) -> np.ndarray:
    x = bandnoise(0.22, 900, 5000)
    t = np.arange(len(x)) / SR
    return vel * x * np.exp(-t * 22)


def shaker(vel: float) -> np.ndarray:
    x = bandnoise(0.09, 6000, 14000)
    t = np.arange(len(x)) / SR
    return vel * x * np.exp(-t * 45) * np.minimum(1, t / 0.01)


def add(buf: np.ndarray, sig: np.ndarray, at: float, pan: float = 0.0) -> None:
    i = int(at * SR)
    if i >= buf.shape[0]:
        return
    j = min(buf.shape[0], i + len(sig))
    left, right = np.cos((pan + 1) * np.pi / 4), np.sin((pan + 1) * np.pi / 4)
    buf[i:j, 0] += sig[: j - i] * left * 1.414
    buf[i:j, 1] += sig[: j - i] * right * 1.414


def section(bar: int) -> str:
    t = bar * BAR
    if t < 15:
        return "intro"
    if t < 40:
        return "build"
    if t < 65:
        return "full"
    if t < 125:
        return "demo"
    if t < 155:
        return "lift"
    return "outro"


FINAL = 165.0  # the closing chord lands on bar 66 and rings out to the end of the film
BOUNDARIES = {15.0: 0.5, 40.0: 1.0, 65.0: 1.0, 125.0: 1.0, 155.0: 0.6}  # section start -> transition strength


def swell(dur: float, strength: float) -> np.ndarray:
    """Filtered noise that rises into a section boundary (a soft reverse-cymbal)."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    x = rng.standard_normal(n)
    cutoff = 400 + 7000 * (t / dur) ** 2
    y = np.zeros(n)
    acc = 0.0
    for i in range(n):
        a = np.exp(-2 * np.pi * cutoff[i] / SR)
        acc = (1 - a) * x[i] + a * acc
        y[i] = acc
    y = y / (np.abs(y).max() + 1e-9)
    return y * (t / dur) ** 2.2 * 0.16 * strength


def impact(strength: float) -> np.ndarray:
    n = int(1.6 * SR)
    t = np.arange(n) / SR
    f = 42 + 50 * np.exp(-t * 18)
    body = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 5)
    air = bandnoise(1.6, 2000, 9000) * np.exp(-t * 3.2) * 0.12
    return (body * 0.35 + air) * strength


def final_chord() -> np.ndarray:
    dur = FILM - FINAL
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n)
    for k, note in enumerate([53, 57, 60, 64, 67, 72]):  # Fmaj9 voicing
        f = midi(note)
        tone = np.sin(2 * np.pi * f * t) + 0.25 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 2)
        out += tone * np.exp(-t / 1.5) * np.minimum(1, t / (0.004 + 0.01 * k)) * (0.11 if k else 0.13)
    bass_f = midi(29)
    out += (np.sin(2 * np.pi * bass_f * t) + 0.4 * np.sin(2 * np.pi * 2 * bass_f * t)) * np.exp(-t / 1.2) * 0.2
    out += pluck(midi(77), 0.08)[:n] if n <= int(0.9 * SR) else np.pad(pluck(midi(77), 0.08), (0, n - int(0.9 * SR)))
    return out


def music() -> np.ndarray:
    total = int((FILM + 0.5) * SR)
    buf = np.zeros((total, 2))
    bars = int(FILM / BAR) + 1
    pad_cache: dict[int, np.ndarray] = {}
    for bar in range(bars):
        start = bar * BAR
        if start >= FINAL - 1e-6:
            break
        sec = section(bar)
        root, voicing = CHORDS[bar % 4]
        next_start = start + BAR
        into = BOUNDARIES.get(round(next_start, 3))  # this bar leads into a new section
        if bar % 4 not in pad_cache:
            pad_cache[bar % 4] = pad([midi(v) for v in voicing[:3]], BAR, 1.0)
        add(buf, pad_cache[bar % 4] * (0.10 if sec != "intro" else 0.13), start)
        for off, vel in [(0, 0.11), (1.5 * BEAT, 0.075)]:
            for i, v in enumerate(voicing):
                add(buf, ep(midi(v), BEAT * 2.5, vel * (0.8 if i else 1)), start + off + i * 0.012, pan=-0.25 + i * 0.15)
        if sec in ("intro", "build", "full", "lift", "outro") or (sec == "demo" and bar % 2 == 0):
            density = 8 if sec in ("full", "lift") else 4
            for step in range(0, 8, 8 // density):
                note = voicing[ARP[step]] + 12
                vel = {"lift": 0.09, "demo": 0.05}.get(sec, 0.075)
                add(buf, pluck(midi(note), vel), start + step * BEAT / 2, pan=0.35)
        if sec == "lift":
            melody = [72, 74, 76, 77, 76, 74, 72, 69]
            add(buf, pluck(midi(melody[bar % 8]), 0.07), start + 3 * BEAT, pan=-0.3)
        if sec != "intro":
            add(buf, bass(midi(root), BEAT * 1.8, 0.16), start)
            add(buf, bass(midi(root), BEAT * 1.2, 0.12), start + 2 * BEAT)
            add(buf, bass(midi(root + 7), BEAT * 0.6, 0.10), start + 3.5 * BEAT)
        drums = sec in ("full", "demo", "lift")
        if drums:
            for b in (0, 2):
                add(buf, kick(0.5), start + b * BEAT)
            for b in (1, 3) if not into else (1,):
                add(buf, clap(0.1), start + b * BEAT, pan=0.1)
        if sec in ("build", "full", "demo", "lift"):
            for e in range(8 if not into else 6):
                add(buf, shaker(0.05 if e % 2 else 0.032), start + e * BEAT / 2, pan=0.4)
        if into:
            # a short fill on the last beat, then a swell that lands on the next downbeat
            if drums or sec == "build":
                for k in range(4):
                    add(buf, clap(0.05 + 0.025 * k), start + 3 * BEAT + k * BEAT / 4, pan=0.1)
            sw = swell(BEAT * (2 if into >= 1 else 1), into)
            add(buf, sw, next_start - len(sw) / SR)
            if round(next_start, 3) in (40.0, 65.0, 125.0):
                add(buf, impact(0.9), next_start)
        if round(next_start, 3) == FINAL:
            # walk up into the closing chord
            for k, note in enumerate([65, 67, 69, 72]):
                add(buf, pluck(midi(note), 0.07), start + 2 * BEAT + k * BEAT / 2, pan=0.2)
            sw = swell(BEAT * 2, 0.7)
            add(buf, sw, FINAL - len(sw) / SR)
    add(buf, final_chord(), FINAL)
    add(buf, kick(0.45), FINAL)
    add(buf, impact(0.6), FINAL)
    # ducking under voices
    gain = np.ones(total)
    for e in EVENTS["events"]:
        if e["type"] not in ("userVoice", "systemVoice"):
            continue
        clip = {"userVoice": {"intersection": 1.9, "another": 0.9}}.get(e["type"], {}).get(e.get("clip"), 5.1)
        start = to_film(e["start"])
        if start is None:
            continue
        a, b = int((start - 0.35) * SR), int((start + clip + 0.4) * SR)
        ramp = int(0.25 * SR)
        gain[a:b] = np.minimum(gain[a:b], 0.38)
        gain[a - ramp : a] = np.minimum(gain[a - ramp : a], np.linspace(1, 0.38, ramp))
        gain[b : b + ramp] = np.minimum(gain[b : b + ramp], np.linspace(0.38, 1, ramp))
    buf *= gain[:, None]
    # fade in/out, soft clip, normalise
    fade_in, fade_out = int(0.4 * SR), int(0.2 * SR)  # the closing chord decays on its own
    end = int(FILM * SR)
    buf[:fade_in] *= np.linspace(0, 1, fade_in)[:, None]
    buf[end - fade_out : end] *= np.linspace(1, 0, fade_out)[:, None]
    buf[end:] = 0
    buf = np.tanh(buf * 1.4) / 1.4
    return buf / (np.abs(buf).max() + 1e-9) * 0.7


def click(variant: int) -> np.ndarray:
    x = bandnoise(0.03, 1800 + 600 * variant, 7000)
    t = np.arange(len(x)) / SR
    body = np.sin(2 * np.pi * (1100 - 200 * variant) * t) * np.exp(-t * 160)
    return (0.55 * x * np.exp(-t * 260) + 0.5 * body) * 0.9


def key(variant: int) -> np.ndarray:
    x = bandnoise(0.025, 2500 + 900 * variant, 9000)
    t = np.arange(len(x)) / SR
    return x * np.exp(-t * 300) * 0.55


def whoosh(variant: int) -> np.ndarray:
    dur = 0.55
    n = int(dur * SR)
    x = rng.standard_normal(n)
    t = np.arange(n) / SR
    cutoff = 300 + 5000 * np.sin(np.pi * t / dur) ** 2 * (1 if variant == 0 else 0.7)
    y = np.zeros(n)
    acc = 0.0
    for i in range(n):
        a = np.exp(-2 * np.pi * cutoff[i] / SR)
        acc = (1 - a) * x[i] + a * acc
        y[i] = acc
    y *= np.sin(np.pi * t / dur) ** 1.5
    return y / (np.abs(y).max() + 1e-9) * 0.45


def pop() -> np.ndarray:
    n = int(0.12 * SR)
    t = np.arange(n) / SR
    f = 380 + 500 * np.exp(-t * 40)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 32) * 0.5


def write(path: Path, data: np.ndarray) -> None:
    if data.ndim == 1:
        data = np.stack([data, data], axis=1)
    pcm = (np.clip(data, -1, 1) * 32767).astype(np.int16)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    write(OUT / "music.wav", music())
    for v in range(3):
        write(OUT / f"click-{v}.wav", click(v))
        write(OUT / f"key-{v}.wav", key(v))
    for v in range(2):
        write(OUT / f"whoosh-{v}.wav", whoosh(v))
    write(OUT / "pop.wav", pop())
    print("audio written to", OUT)
