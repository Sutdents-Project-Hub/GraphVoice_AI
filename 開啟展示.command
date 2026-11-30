#!/bin/bash
# 在 macOS 雙擊即可啟動本機展示：沿用已在執行的服務，否則啟動 FastAPI（8100）與 Next.js 正式版（3215）並開啟瀏覽器。
# 需先依 README 安裝後端環境並在 web/ 執行 pnpm build。加 --check 只檢查不開瀏覽器。
set -euo pipefail
export PATH="/opt/homebrew/opt/node@24/bin:/opt/homebrew/bin:/usr/local/opt/node@24/bin:/usr/local/bin:$PATH"
export NEXT_TELEMETRY_DISABLED=1

if (( $# > 1 )) || [[ -n "${1:-}" && "${1:-}" != --check ]]; then
  printf '用法：%s [--check]\n' "$0" >&2
  exit 2
fi

repo_dir="${GRAPHVOICE_DEMO_REPO:-$(cd "$(dirname "$0")" && pwd)}"
web_url=http://127.0.0.1:3215
api_url=http://127.0.0.1:8100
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
    if "$probe"; then return 0; fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 1
  done
  tail -n 20 "$logfile" >&2
  fail "$label 未啟動。請檢查埠號是否已被使用。"
}

[[ -x "$repo_dir/backend/.venv/bin/python" ]] || fail '找不到後端環境，請依專案 README 安裝，或設定 GRAPHVOICE_DEMO_REPO。'
[[ -f "$repo_dir/web/.next/BUILD_ID" ]] || fail '找不到前端正式建置，請依專案 README 執行 pnpm build。'
[[ "$(node -p 'process.versions.node.split(".")[0]')" == 24 ]] || fail '請使用 Node.js 24。'
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
run_dir="$(mktemp -d -t graphvoice-demo)"

if ! api_ready; then
  (
    cd "$repo_dir/backend"
    exec env -u OPENAI_API_KEY GRAPHVOICE_AI_ENABLED=false GRAPHVOICE_REQUEST_BUDGET=0 \
      GRAPHVOICE_ASR=local_whisper GRAPHVOICE_TTS=system \
      .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100 --no-access-log
  ) >"$run_dir/backend.log" 2>&1 &
  api_pid=$!
  await_ready '本機 API' api_ready "$api_pid" "$run_dir/backend.log"
fi

if ! web_ready; then
  (
    cd "$repo_dir/web"
    exec node node_modules/.bin/../next/dist/bin/next start --hostname 127.0.0.1 --port 3215
  ) >"$run_dir/web.log" 2>&1 &
  web_pid=$!
  await_ready '展示網頁' web_ready "$web_pid" "$run_dir/web.log"
fi

printf 'GraphVoice_AI 展示工作台 %s\n' "$web_url"
curl --noproxy '*' -fsS --max-time 3 "$api_url/v1/capabilities"
printf '\n'
if [[ "${1:-}" == --check ]]; then exit 0; fi
open "$web_url"
if [[ -n "$web_pid" || -n "$api_pid" ]]; then
  printf '展示期間請保留此視窗。結束時按 Control-C。\n'
  wait "${web_pid:-$api_pid}"
fi
