# GraphVoice_AI 後端

FastAPI 負責圖像驗證、Tesseract 刻度辨識、OpenCV 彩線擬合、座標校驗、確定性問答與語音。Pydantic 產生 OpenAPI，供前端生成 TypeScript 契約。

## 安裝與啟動

已使用 Python 3.13 和 Tesseract 5.5.2 的 `eng` 權重驗證。從本目錄執行。

```bash
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
tesseract --list-langs
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100 --no-access-log
```

存活檢查在 [healthz](http://127.0.0.1:8100/healthz)，可用元件在 [capabilities](http://127.0.0.1:8100/v1/capabilities)。前端的預設來源為 `http://127.0.0.1:3215` 或 `http://localhost:3215`。

`GET /v1/evaluation-summary` 提供已封存的圖表與語音聚合證據與雜湊。比較高低、斜率與軸交點沿用 `POST /v1/scenes/{scene_id}/questions`，由本機已校驗場景計算。 [API 契約](../docs/api-contract.md)

### 本機繁中語音

安裝 `whisper-cli` 與 `ffmpeg`，並準備下列多語模型。可透過 [whisper.cpp 官方下載腳本](https://github.com/ggml-org/whisper.cpp/blob/master/models/download-ggml-model.sh) 下載 `base`，或從腳本指定的官方模型庫下載固定修訂。這是執行所需的模型權重，約 148 MB。

```bash
mkdir -p "$HOME/Library/Caches/graphvoice-ai/models"
curl -fL 'https://huggingface.co/ggerganov/whisper.cpp/resolve/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-base.bin' \
  -o "$HOME/Library/Caches/graphvoice-ai/models/ggml-base.bin"
shasum -a 256 "$HOME/Library/Caches/graphvoice-ai/models/ggml-base.bin"
```

SHA-256 為 `60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe`。啟動時會核對雜湊。模型可另放其他路徑，透過 `GRAPHVOICE_WHISPER_MODEL` 指定完整位置。macOS 的 Meijia（zh-TW）經 `say` 配合 `ffmpeg` 轉成可播放 WAV。瀏覽器本機語音或螢幕閱讀器也可讀取答案。

本機轉寫預設提供繁中數學上下文。可設 `GRAPHVOICE_WHISPER_MATH_PROMPT=false` 後重啟服務切回原設定。原始逐字稿會保留，介面會提示核對可能誤辨的數字、負號及詞彙。配對測試的素材、計分規則和殘留錯誤見 [研究評測](../docs/research-evaluation.md)。

### 選用 OpenAI

將 `.env.example` 複製為私有 `.env`，設定自己取得的 key。填入正在使用的模型 ID 與允許的請求數，再明確設定 `GRAPHVOICE_AI_ENABLED=true`。建議先以 `gpt-6.2-sol`、`low` 開始檢查候選格式，研究基線可另指定同一模型、`medium` 並紀錄模型版本。需要雲端錄音轉寫時將 `GRAPHVOICE_ASR=openai`，並確認轉寫引擎具體 ID 和使用授權。啟動命令加 `--env-file .env` 才會載入檔案。API key 存在後端。

影像候選及意圖送出需工作台授權選項。外部模型只可回傳候選或白名單意圖，數值答案由本機校驗後的場景計算。語音提供者與傳輸位置會在錄音確認流程說明。研究批次可用 `--dry-run` 查配對範圍和試算。實際雲端評測需要 `--allow-cloud`、核准的請求額度和 `--max-estimated-cost`。本次完成乾跑。

## 驗證

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check app scripts tests
.venv/bin/python -m mypy app
```

[API 契約](../docs/api-contract.md) 記錄路由、場景及錯誤， [研究說明](../docs/research-evaluation.md) 記錄可重建資料的命令。場景與證據使用有上限的記憶體，模型轉寫的暫存錄音在單次請求後移除。

內建範例的數字刻度使用 Matplotlib 隨附的 DejaVu Sans 字型；授權文件隨套件提供。範例由 Pillow 在執行時繪製。
