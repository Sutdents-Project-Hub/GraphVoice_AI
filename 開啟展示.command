#!/bin/bash
# macOS 本機語音版。使用專屬 loopback 埠，不接管開發環境或 Docker。
# --check 驗證後關閉；--serve 保留服務但不開啟瀏覽器。
set -euo pipefail
export PATH="/opt/homebrew/opt/node@24/bin:/opt/homebrew/bin:/usr/local/opt/node@24/bin:/usr/local/bin:$PATH"
export NEXT_TELEMETRY_DISABLED=1
export GRAPHVOICE_LOCAL_DEV=1

if (( $# > 1 )) || [[ -n "${1:-}" && "${1:-}" != --check && "${1:-}" != --serve ]]; then
  printf '用法：%s [--check|--serve]\n' "$0" >&2
  exit 2
fi

repo_dir="${GRAPHVOICE_DEMO_REPO:-$(cd "$(dirname "$0")" && pwd)}"
web_url=http://127.0.0.1:3216
api_url=http://127.0.0.1:8101
api_pid=
web_pid=
run_dir=

fail() {
  printf '%s\n' "$*" >&2
  exit 1
}

cleanup() {
  for pid in "$web_pid" "$api_pid"; do
    if [[ -n "$pid" ]]; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done
  if [[ -n "$run_dir" ]]; then
    rm -f "$run_dir/backend.log" "$run_dir/web.log"
    rmdir "$run_dir"
  fi
}

api_ready() {
  local capabilities
  capabilities="$(curl --noproxy '*' -fsS --max-time 3 "$api_url/v1/capabilities" 2>/dev/null)" || return 1
  "$repo_dir/backend/.venv/bin/python" -c 'import json,sys; c=json.load(sys.stdin); sys.exit(not (c.get("local_ocr") is True and c.get("vision_provider") is False and c.get("intent_provider") is False and c.get("transcription") != "openai" and c.get("speech") != "openai"))' <<< "$capabilities" 2>/dev/null
}

web_ready() {
  local html
  html="$(curl --noproxy '*' -fsS --max-time 8 "$web_url" 2>/dev/null)" || return 1
  [[ "$html" == *GraphVoice* ]]
}

await_ready() {
  local label="$1" probe="$2" pid="$3" logfile="$4"
  for ((attempt=0; attempt<30; attempt++)); do
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    if "$probe" && kill -0 "$pid" 2>/dev/null; then return 0; fi
    sleep 1
  done
  tail -n 20 "$logfile" >&2
  fail "$label 未啟動。請檢查埠號是否已被使用。"
}

[[ -x "$repo_dir/backend/.venv/bin/python" ]] || fail '找不到後端環境，請依專案 README 安裝，或設定 GRAPHVOICE_DEMO_REPO。'
[[ -f "$repo_dir/web/.next/BUILD_ID" ]] || fail '找不到前端正式建置，請在 web 目錄執行 GRAPHVOICE_LOCAL_DEV=1 pnpm build。'
[[ "$(node -p 'process.versions.node.split(".")[0]')" == 24 ]] || fail '請使用 Node.js 24。'
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
run_dir="$(mktemp -d -t graphvoice-demo)"

# 避免同埠舊程序讓就緒檢查誤判。只關閉本視窗建立的子程序。
"$repo_dir/backend/.venv/bin/python" - <<'PY'
import socket
for port in (3216, 8101):
    with socket.socket() as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            raise SystemExit(f"無法使用本機 {port}，若已有展示視窗請先按 Control-C 關閉。")
PY
if ! node -e 'const fs = require("node:fs"); const {config} = JSON.parse(fs.readFileSync(process.argv[1], "utf8")); process.exit(config.env?.NEXT_PUBLIC_GRAPHVOICE_MODE === "local" ? 0 : 1)' "$repo_dir/web/.next/required-server-files.json" 2>/dev/null; then
  fail '展示需要本機版網頁，請在 web 目錄執行 GRAPHVOICE_LOCAL_DEV=1 pnpm build。'
fi

(
  cd "$repo_dir/backend"
  exec env -u OPENAI_API_KEY GRAPHVOICE_AI_ENABLED=false GRAPHVOICE_REQUEST_BUDGET=0 \
    GRAPHVOICE_ALLOWED_ORIGIN="$web_url" GRAPHVOICE_ASR=local_whisper GRAPHVOICE_TTS=system \
    .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8101 --no-access-log
) >"$run_dir/backend.log" 2>&1 &
api_pid=$!
await_ready '本機 API' api_ready "$api_pid" "$run_dir/backend.log"

(
  cd "$repo_dir/web"
  exec node node_modules/.bin/../next/dist/bin/next start --hostname 127.0.0.1 --port 3216
) >"$run_dir/web.log" 2>&1 &
web_pid=$!
await_ready '展示網頁' web_ready "$web_pid" "$run_dir/web.log"

printf 'GraphVoice_AI 本機展示 %s\n' "$web_url"
caps="$(curl --noproxy '*' -fsS --max-time 3 "$api_url/v1/capabilities")"
if "$repo_dir/backend/.venv/bin/python" -c 'import json,sys; c=json.load(sys.stdin); sys.exit(not (c["transcription"]=="local_whisper" and c["speech"]=="system"))' <<< "$caps"; then
  printf '已偵測本機 Whisper 與系統朗讀。請實際錄一句話，確認逐字稿、負號及耳機音量。\n'
else
  printf '語音元件不齊全，請檢查 whisper-cli、base 權重、ffmpeg、say。鍵盤問答仍可用。\n%s\n' "$caps" >&2
  if [[ "${1:-}" == --check ]]; then exit 1; fi
fi
case "${1:-}" in
  --check) exit 0 ;;
  --serve) ;;
  *) open "$web_url" ;;
esac
printf '展示期間請保留此視窗。結束時按 Control-C。\n'
while kill -0 "$api_pid" 2>/dev/null && kill -0 "$web_pid" 2>/dev/null; do sleep 1; done
fail '展示服務意外結束，請重新開啟。'
