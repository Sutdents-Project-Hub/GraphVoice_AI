"""把 screencast 的不定時畫面轉成 30 fps 固定幀率 MP4（保留 2 倍解析度，供剪輯時放大）。"""
import json
import subprocess
from pathlib import Path

here = Path(__file__).parent
data = json.loads((here / "out/events.json").read_text())
frames = data["frames"]
end = max(e["t"] for e in data["events"]) + 0.5
lines = []
for i, frame in enumerate(frames):
    nxt = frames[i + 1]["t"] if i + 1 < len(frames) else end
    lines.append(f"file 'frames/{frame['file']}'\nduration {max(nxt - frame['t'], 0.001):.4f}")
lines.append(f"file 'frames/{frames[-1]['file']}'")
(here / "out/concat.txt").write_text("\n".join(lines) + "\n")
subprocess.run(
    ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", "out/concat.txt",
     "-vf", "fps=30,format=yuv420p", "-c:v", "libx264", "-preset", "slow", "-crf", "18", "-g", "15",
     "-movflags", "+faststart", "out/operation.mp4"],
    check=True, cwd=here,
)
print("first frame t", frames[0]["t"], "end", end)
