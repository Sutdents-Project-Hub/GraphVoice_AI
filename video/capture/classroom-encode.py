"""把 screencast 的不定時畫面轉成 30 fps 固定幀率 MP4（1600×900，字幕已錄入）。"""
import json
import subprocess
from pathlib import Path

here = Path(__file__).parent
data = json.loads((here / "out-classroom/events.json").read_text())
frames = data["frames"]
end = max(e["t"] for e in data["events"]) + 0.5
lines = []
for i, frame in enumerate(frames):
    nxt = frames[i + 1]["t"] if i + 1 < len(frames) else end
    lines.append(f"file 'frames/{frame['file']}'\noption framerate 1000\nduration {max(nxt - frame['t'], 0.001):.4f}")
lines.append(f"file 'frames/{frames[-1]['file']}'")
(here / "out-classroom/concat.txt").write_text("\n".join(lines) + "\n")
subprocess.run(
    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", "out-classroom/concat.txt",
     "-vf", "scale=in_range=full:out_range=tv,fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "25", "-g", "15",
     "-color_range", "tv", "-movflags", "+faststart", "../../docs/delivery/GraphVoice_AI-課堂示範.mp4"],
    check=True, cwd=here,
)
print("first frame t", frames[0]["t"], "end", end)
