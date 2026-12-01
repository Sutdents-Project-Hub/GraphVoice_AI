"""Assemble the HyperFrames project in video/film from the plan, the recording events and scene templates.

Writes compositions/{intro,problem,tech,data,outro}.html (templates + shared CSS),
compositions/demo.html (cut recording, camera, highlight rings, voice status),
compositions/captions.html (variety-style captions) and index.html (scene hosts and the audio mix).
Usage: python3 video/tools/build.py
"""

import html
import json
import wave
from pathlib import Path

from plan import CAMERA, CAPTIONS, DEMO_START, FILM, RINGS, SCENES, SEGMENTS, to_film

TOOLS = Path(__file__).resolve().parent
VIDEO = TOOLS.parent
FILM_DIR = VIDEO / "film"
COMP = FILM_DIR / "compositions"
EVENTS = json.loads((VIDEO / "capture" / "events.json").read_text())["events"]
COMMON = (TOOLS / "common.css").read_text()
K = 1.2  # recording logical px -> film px
REC_ZOOM = 2  # recording px are 2x logical


def wav_seconds(path: Path) -> float:
    with wave.open(str(path)) as w:
        return w.getnframes() / w.getframerate()


def demo_local(film_t: float) -> float:
    return round(film_t - DEMO_START, 3)


# ---------------------------------------------------------------- scenes from templates
def write_templates() -> None:
    COMP.mkdir(parents=True, exist_ok=True)
    for name in ("intro", "problem", "tech", "data", "outro"):
        src = (TOOLS / "scenes" / f"{name}.html").read_text()
        (COMP / f"{name}.html").write_text(src.replace("{{COMMON_CSS}}", COMMON))


# ---------------------------------------------------------------- voice windows
def voice_windows() -> list[dict]:
    audio = FILM_DIR / "assets" / "audio"
    lengths = {
        "intersection": wav_seconds(audio / "user-01.wav"),
        "another": wav_seconds(audio / "user-02.wav"),
        "01-系統回答-intersection.wav": wav_seconds(audio / "system-01.wav"),
        "03-系統回答-read_y.wav": wav_seconds(audio / "system-02.wav"),
    }
    files = {
        "intersection": "user-01.wav",
        "another": "user-02.wav",
        "01-系統回答-intersection.wav": "system-01.wav",
        "03-系統回答-read_y.wav": "system-02.wav",
    }
    spoken = {
        "intersection": "「兩條線在哪裡相交？」",
        "another": "「另一條呢？」",
        "01-系統回答-intersection.wav": "「圖內交點約在 x 等於 0.36，y 等於 0.32」",
        "03-系統回答-read_y.wav": "「線 B 在 x 等於 −2.5 時，y 約為 1.27」",
    }
    out = []
    for e in EVENTS:
        if e["type"] not in ("userVoice", "systemVoice"):
            continue
        start = to_film(e["start"])
        if start is None:
            raise SystemExit(f"voice at {e['start']} falls in a cut")
        out.append({"who": "user" if e["type"] == "userVoice" else "system", "start": round(start, 3), "dur": round(lengths[e["clip"]], 3), "file": files[e["clip"]], "text": spoken[e["clip"]]})
    return out


def transcribe_windows() -> list[tuple[float, float]]:
    out = []
    pending = None
    for e in EVENTS:
        if e["type"] == "click" and e.get("label") == "確認並轉成文字":
            pending = to_film(e["t"])
        if e["type"] == "mark" and e.get("label") == "transcript" and pending is not None:
            end = to_film(e["t"])
            if end is not None:
                out.append((pending, end))
            pending = None
    return out


# ---------------------------------------------------------------- demo composition
def camera_transform(cx: float, cy: float, s: float) -> tuple[float, float]:
    px, py = cx * K, cy * K
    x = min(0.0, max(1920 - 1920 * s, 960 - s * px))
    y = min(0.0, max(1080 - 1080 * s, 540 - s * py))
    return round(x, 1), round(y, 1)


def demo_html(voices: list[dict]) -> str:
    seg_starts = {round(s, 3) for s, _, _ in SEGMENTS}
    videos = []
    t = DEMO_START
    for i, (start, end, rate) in enumerate(SEGMENTS):
        dur = (end - start) / rate
        videos.append(
            f'<video id="dm-v{i}" class="clip dm-video" src="assets/video/operation.mp4" muted playsinline '
            f'data-start="{demo_local(t)}" data-duration="{round(dur, 3)}" data-media-start="{start}" '
            f'data-playback-rate="{rate}" data-track-index="0"></video>'
        )
        t += dur
    cuts = []
    acc = DEMO_START
    for start, end, rate in SEGMENTS[:-1]:
        acc += (end - start) / rate
        cuts.append(demo_local(acc))
    cam = []
    prev = None
    for i, (src, cx, cy, s) in enumerate(CAMERA):
        ft = to_film(src)
        if ft is None:
            continue
        x, y = camera_transform(cx, cy, s)
        lt = demo_local(ft)
        if prev is None or round(src, 3) in seg_starts:
            cam.append(f'tl.set("#dm-cam", {{ x: {x}, y: {y}, scale: {s} }}, {lt});')
        else:
            nxt = CAMERA[i + 1][0] if i + 1 < len(CAMERA) else src + 2
            gap = (to_film(nxt) or ft + 2) - ft
            dur = round(max(0.45, min(0.85, gap * 0.6)), 2)
            cam.append(f'tl.to("#dm-cam", {{ x: {x}, y: {y}, scale: {s}, duration: {dur}, ease: "power2.inOut" }}, {lt});')
        prev = (x, y, s)
    rings = []
    ring_tw = []
    for i, (src, dur, x, y, w, h) in enumerate(RINGS):
        ft = to_film(src)
        if ft is None:
            continue
        pad = 10
        X, Y, W, H = (x - pad) * K, (y - pad) * K, (w + 2 * pad) * K, (h + 2 * pad) * K
        rings.append(
            f'<svg id="dm-ring{i}" class="clip dm-ring" data-start="{demo_local(ft)}" data-duration="{dur}" data-track-index="2" '
            f'style="left:{X - 8:.1f}px;top:{Y - 8:.1f}px;width:{W + 16:.1f}px;height:{H + 16:.1f}px" viewBox="0 0 {W + 16:.1f} {H + 16:.1f}">'
            f'<rect x="8" y="8" width="{W:.1f}" height="{H:.1f}" rx="{min(H / 2, 26):.1f}" pathLength="100" /></svg>'
        )
        lt = demo_local(ft)
        ring_tw.append(f'tl.fromTo("#dm-ring{i} rect", {{ strokeDashoffset: 100 }}, {{ strokeDashoffset: 0, duration: 0.55, ease: "power2.out" }}, {lt});')
        ring_tw.append(f'tl.to("#dm-ring{i}", {{ opacity: 0, duration: 0.2 }}, {round(lt + dur - 0.22, 3)});')
    pills = []
    pill_tw = []
    for i, v in enumerate(voices):
        label = "用戶說話中…" if v["who"] == "user" else "系統回話中…"
        icon = (
            '<path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3Z"/><path d="M19 11a7 7 0 0 1-14 0M12 18v3"/>'
            if v["who"] == "user"
            else '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 9a4 4 0 0 1 0 6M19.5 6.5a8 8 0 0 1 0 11"/>'
        )
        start, dur = v["start"] - 0.25, v["dur"] + 0.55
        bars = "".join(f'<i class="b{k}"></i>' for k in range(5))
        pills.append(
            f'<div id="dm-pill{i}" class="clip dm-pill dm-{v["who"]}" data-start="{demo_local(start)}" data-duration="{round(dur, 3)}" data-track-index="3">'
            f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{icon}</svg>'
            f'<span>{label}</span><b class="dm-wave">{bars}</b></div>'
        )
        lt = demo_local(start)
        pill_tw.append(f'tl.fromTo("#dm-pill{i}", {{ opacity: 0, y: -20, scale: 0.9 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.3, ease: "back.out(2)" }}, {lt});')
        for k in range(5):
            reps = max(1, int(dur / 0.18))
            pill_tw.append(
                f'tl.fromTo("#dm-pill{i} .b{k}", {{ scaleY: 0.3 }}, {{ scaleY: 1, duration: {0.14 + 0.03 * k:.2f}, ease: "sine.inOut", yoyo: true, repeat: {reps} }}, {round(lt + 0.05 * k, 3)});'
            )
        pill_tw.append(f'tl.to("#dm-pill{i}", {{ opacity: 0, duration: 0.18 }}, {round(lt + dur - 0.2, 3)});')
    for j, (a, b) in enumerate(transcribe_windows()):
        i = len(voices) + j
        pills.append(
            f'<div id="dm-pill{i}" class="clip dm-pill dm-busy" data-start="{demo_local(a)}" data-duration="{round(max(b - a + 0.3, 1.9), 3)}" data-track-index="3">'
            '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M4 6h16M4 12h10M4 18h13"/></svg>'
            '<span>本機語音辨識中…</span></div>'
        )
        pill_tw.append(f'tl.fromTo("#dm-pill{i}", {{ opacity: 0, y: -20 }}, {{ opacity: 1, y: 0, duration: 0.3, ease: "expo.out" }}, {demo_local(a)});')
        pill_tw.append(f'tl.to("#dm-pill{i}", {{ opacity: 0, duration: 0.18 }}, {round(demo_local(a) + max(b - a + 0.3, 1.9) - 0.2, 3)});')
    css = COMMON + """
    #dm-cam { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; transform-origin: 0 0; }
    .dm-video { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; object-fit: cover; }
    .dm-ring { position: absolute; overflow: visible; }
    .dm-ring rect { fill: none; stroke: #ffb400; stroke-width: 7; stroke-dasharray: 100 120; filter: drop-shadow(0 2px 6px rgb(20 28 56 / 35%)); }
    .dm-pill { position: absolute; left: 0; right: 0; top: 64px; width: max-content; margin: 0 auto; display: flex; align-items: center; gap: 18px; padding: 18px 34px; border-radius: 999px; font-size: 40px; font-weight: 600; color: #fff; box-shadow: 0 14px 40px rgb(20 28 56 / 28%); white-space: nowrap; }
    .dm-pill svg { width: 44px; height: 44px; flex: 0 0 auto; }
    .dm-user { background: #2443b8; }
    .dm-system { background: #141a2e; }
    .dm-busy { background: #ffffff; color: #141a2e; }
    .dm-wave { display: flex; align-items: center; gap: 6px; height: 40px; }
    .dm-wave i { display: block; width: 7px; height: 36px; border-radius: 4px; background: currentColor; transform-origin: 50% 50%; }
    #dm-open { position: absolute; inset: 0; display: flex; align-items: center; justify-content: center; background: #f5f6f8; }
    #dm-open div { display: flex; align-items: center; gap: 22px; font-size: 84px; font-weight: 600; white-space: nowrap; }
    #dm-open b { color: #2443b8; font-weight: 600; }
    #dm-close { position: absolute; inset: 0; background: #f5f6f8; }
    """
    body = "\n      ".join(videos + rings)
    blur = ['tl.set("#dm-cam", { filter: "blur(0px)" }, 0);']
    for c in cuts:
        blur.append(f'tl.to("#dm-cam", {{ filter: "blur(10px)", duration: 0.14, ease: "power2.in" }}, {round(c - 0.14, 3)});')
        blur.append(f'tl.to("#dm-cam", {{ filter: "blur(0px)", duration: 0.22, ease: "power2.out" }}, {c});')
    blur.append('tl.fromTo("#dm-close", { opacity: 0 }, { opacity: 1, duration: 0.45, ease: "power2.in" }, 59.5);')
    script = "\n    ".join(cam + ring_tw + blur)
    return f"""<template>
  <style>{css}</style>
  <div id="root" data-composition-id="demo" data-width="1920" data-height="1080">
    <div id="dm-cam">
      {body}
    </div>
    <div id="dm-open"><div><svg class="ruler" style="width:64px;height:46px;color:#2443b8" viewBox="0 0 34 24"><path d="M3 22V2M12 22V11M22 22V11M31 22V2" stroke="currentColor" stroke-width="3.5" stroke-linecap="round" /></svg>實際操作<b>從一張座標圖開始</b></div></div>
    <div id="dm-close"></div>
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    tl.fromTo("#dm-open div", {{ opacity: 0, filter: "blur(10px)" }}, {{ opacity: 1, filter: "blur(0px)", duration: 0.3 }}, 0.05);
    tl.to("#dm-open", {{ clipPath: "inset(0 0 0 100%)", duration: 0.45, ease: "power3.inOut" }}, 1.95);
    {script}
    window.__timelines["demo"] = tl;
  </script>
</template>
"""


# ---------------------------------------------------------------- captions
MIC = '<path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3Z"/><path d="M19 11a7 7 0 0 1-14 0M12 18v3"/>'
SPK = '<path d="M4 9h4l5-4v14l-5-4H4z"/><path d="M17 9a4 4 0 0 1 0 6M19.5 6.5a8 8 0 0 1 0 11"/>'
LINES = '<path d="M4 6h16M4 12h10M4 18h13"/>'


def caption_groups(voices: list[dict]) -> list[tuple[float, float, str, str, str]]:
    groups = [(a, b, txt, hl, "say") for a, b, txt, hl in CAPTIONS]
    for v in voices:
        groups.append((v["start"] - 0.25, v["start"] + v["dur"] + 0.4, v["text"], "", v["who"]))
    for a, b in transcribe_windows():
        groups.append((a, a + max(b - a + 0.3, 1.9), "", "", "busy"))
    return sorted(groups)


def captions_html(voices: list[dict]) -> str:
    items, tw = [], []
    host_start = DEMO_START
    for i, (a, b, txt, hl, kind) in enumerate(caption_groups(voices)):
        safe = html.escape(txt)
        if hl:
            safe = safe.replace(html.escape(hl), f'<span class="hl">{html.escape(hl)}</span>', 1)
        lt, ld = round(a - host_start, 3), round(b - a, 3)
        if kind in ("user", "system", "busy"):
            icon, label = {"user": (MIC, "用戶說話中…"), "system": (SPK, "系統回話中…"), "busy": (LINES, "本機語音辨識中…")}[kind]
            wave = "" if kind == "busy" else '<b class="wave">' + "".join(f'<i class="w{k}"></i>' for k in range(5)) + "</b>"
            quote = f"<p>{safe}</p>" if txt else ""
            items.append(
                f'<div id="cap{i}" class="clip cap cap-{kind}" data-start="{lt}" data-duration="{ld}" data-track-index="0">'
                f'<div class="vlabel"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">{icon}</svg><span>{label}</span>{wave}</div>{quote}</div>'
            )
            tw.append(f'tl.fromTo("#cap{i} .vlabel", {{ opacity: 0, y: 24, scale: 0.85 }}, {{ opacity: 1, y: 0, scale: 1, duration: 0.3, ease: "back.out(2)" }}, {lt});')
            if txt:
                tw.append(f'tl.fromTo("#cap{i} p", {{ opacity: 0, scale: 0.8 }}, {{ opacity: 1, scale: 1, duration: 0.3, ease: "back.out(2)" }}, {round(lt + 0.12, 3)});')
            if wave:
                reps = max(1, int(ld / 0.17))
                for k in range(5):
                    tw.append(f'tl.fromTo("#cap{i} .w{k}", {{ scaleY: 0.3 }}, {{ scaleY: 1, duration: {0.13 + 0.03 * k:.2f}, ease: "sine.inOut", yoyo: true, repeat: {reps} }}, {round(lt + 0.05 * k, 3)});')
            tw.append(f'tl.to("#cap{i} > *", {{ opacity: 0, duration: 0.15, ease: "power2.in" }}, {round(lt + ld - 0.16, 3)});')
            continue
        items.append(f'<div id="cap{i}" class="clip cap cap-{kind}" data-start="{lt}" data-duration="{ld}" data-track-index="0"><p>{safe}</p></div>')
        tw.append(f'tl.fromTo("#cap{i} p", {{ opacity: 0, scale: 0.7, rotation: -2 }}, {{ opacity: 1, scale: 1, rotation: 0, duration: 0.32, ease: "back.out(2.4)" }}, {lt});')
        if hl:
            tw.append(f'tl.fromTo("#cap{i} .hl", {{ scale: 1 }}, {{ scale: 1.12, duration: 0.18, ease: "power2.out" }}, {round(lt + 0.32, 3)});')
        tw.append(f'tl.to("#cap{i} p", {{ opacity: 0, scale: 0.92, duration: 0.14, ease: "power2.in" }}, {round(lt + ld - 0.15, 3)});')
    css = COMMON.replace("background-color: var(--paper);", "background: transparent;").replace("background-image:", "--unused:") + """
    .cap { position: absolute; left: 0; top: 0; width: 1920px; height: 1080px; }
    .cap p { position: absolute; left: 0; right: 0; bottom: 92px; text-align: center; font-size: 66px; font-weight: 600; line-height: 1.2; color: #fff; white-space: nowrap;
      text-shadow: 0 0 1px #141a2e, 4px 0 0 #141a2e, -4px 0 0 #141a2e, 0 4px 0 #141a2e, 0 -4px 0 #141a2e, 3px 3px 0 #141a2e, -3px 3px 0 #141a2e, 3px -3px 0 #141a2e, -3px -3px 0 #141a2e, 0 10px 18px rgb(20 28 56 / 45%); }
    .cap .hl { display: inline-block; color: #ffd23f; }
    .cap-user p, .cap-system p { font-size: 58px; }
    .vlabel { position: absolute; left: 0; right: 0; bottom: 196px; width: max-content; margin: 0 auto; display: flex; align-items: center; gap: 16px; padding: 14px 30px; border-radius: 999px; font-size: 38px; font-weight: 600; line-height: 1; color: #fff; white-space: nowrap; box-shadow: 0 12px 32px rgb(20 28 56 / 30%); }
    .vlabel svg { width: 40px; height: 40px; flex: 0 0 auto; }
    .cap-user .vlabel { background: #2443b8; }
    .cap-system .vlabel { background: #141a2e; }
    .cap-busy .vlabel { top: 64px; bottom: auto; color: #141a2e; background: #fff; }
    .wave { display: flex; align-items: center; gap: 6px; height: 36px; }
    .wave i { display: block; width: 6px; height: 32px; border-radius: 3px; background: currentColor; }
    """
    # the caption root must stay transparent: drop the graph-paper background lines entirely
    css = css.replace("--unused:", "--unused-bg:")
    return f"""<template>
  <style>{css}
    #root {{ background: transparent !important; background-image: none !important; }}
  </style>
  <div id="root" data-composition-id="captions" data-width="1920" data-height="1080">
    {"".join(items)}
  </div>
  <script>
    const tl = gsap.timeline({{ paused: true }});
    {chr(10).join("    " + x for x in tw)}
    window.__timelines["captions"] = tl;
  </script>
</template>
"""


# ---------------------------------------------------------------- index + audio mix
def sfx_tags(voices: list[dict]) -> list[str]:
    tags = []
    n = 0

    def add(file: str, at: float, vol: float) -> None:
        nonlocal n
        if at < 0 or at > FILM - 0.2:
            return
        length = round(wav_seconds(FILM_DIR / "assets" / "audio" / file), 3)
        tags.append(f'<audio id="sfx{n}" src="assets/audio/{file}" data-start="{round(at, 3)}" data-duration="{length}" data-volume="{vol}" data-track-index="5"></audio>')
        n += 1

    for k, cut in enumerate([15.0, 40.0, 65.0, 125.0, 155.0]):
        add(f"whoosh-{k % 2}.wav", cut - 0.28, 0.55)
    clicks = keys = 0
    for e in EVENTS:
        ft = to_film(e["t"]) if "t" in e else None
        if ft is None or ft < DEMO_START + 1.0:
            continue
        if e["type"] == "click":
            add(f"click-{clicks % 3}.wav", ft + 0.03, 0.8)
            clicks += 1
        elif e["type"] in ("key", "arrow"):
            add(f"key-{keys % 3}.wav", ft + 0.02, 0.55)
            keys += 1
    for at in [2.35, 40.0 + 13.0, 125.0 + 4.8] + [125.0 + 14.2 + 0.45 * k for k in range(4)] + [125.0 + 23.8 + 0.25 * k for k in range(3)]:
        add("pop.wav", at, 0.5)
    for i, v in enumerate(voices):
        tags.append(f'<audio id="voice{i}" src="assets/audio/{v["file"]}" data-start="{v["start"]}" data-duration="{v["dur"]}" data-volume="1" data-track-index="4"></audio>')
    return tags


def index_html(voices: list[dict]) -> str:
    hosts = []
    for sid, start, dur in SCENES:
        hosts.append(
            f'<div id="{sid}" data-composition-id="{sid}" data-composition-src="compositions/{sid}.html" data-start="{start}" '
            f'data-duration="{dur}" data-track-index="1" data-track-kind="graphics" data-width="1920" data-height="1080"></div>'
        )
    hosts.append(
        f'<div id="captions" data-composition-id="captions" data-composition-src="compositions/captions.html" data-start="{DEMO_START}" '
        f'data-duration="60" data-track-index="2" data-track-kind="captions" data-width="1920" data-height="1080" style="z-index: 5"></div>'
    )
    audio = [f'<audio id="music" src="assets/audio/music.wav" data-start="0" data-duration="{FILM}" data-volume="0.5" data-track-index="3"></audio>']
    audio += sfx_tags(voices)
    return f"""<!doctype html>
<html lang="zh-Hant-TW">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=1920, height=1080" />
    <script src="https://cdn.jsdelivr.net/npm/gsap@3.15.0/dist/gsap.min.js"></script>
    <style>
      * {{ margin: 0; padding: 0; box-sizing: border-box; }}
      html, body {{ margin: 0; width: 1920px; height: 1080px; overflow: hidden; background: #f5f6f8; }}
      #root {{ position: relative; width: 1920px; height: 1080px; background: #f5f6f8; }}
    </style>
  </head>
  <body>
    <div id="root" data-composition-id="main" data-start="0" data-duration="{FILM}" data-width="1920" data-height="1080">
      {chr(10).join("      " + h for h in hosts)}
      {chr(10).join("      " + a for a in audio)}
    </div>
    <script>
      window.__timelines = window.__timelines || {{}};
      window.__timelines["main"] = gsap.timeline({{ paused: true }});
    </script>
  </body>
</html>
"""


if __name__ == "__main__":
    write_templates()
    voices = voice_windows()
    (COMP / "demo.html").write_text(demo_html(voices))
    (COMP / "captions.html").write_text(captions_html(voices))
    (FILM_DIR / "index.html").write_text(index_html(voices))
    (VIDEO / "film" / "timeline.json").write_text(json.dumps({"voices": voices, "transcribe": transcribe_windows()}, ensure_ascii=False, indent=1))
    print("voices", voices)
