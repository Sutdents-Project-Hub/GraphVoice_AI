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

本機轉寫預設提供繁中數學上下文。可設 `GRAPHVOICE_WHISPER_MATH_PROMPT=false` 後重啟服務切回原設定。逐字稿只把常見簡體字形換成繁體（如「线」→「線」，見 `traditional_glyphs`），不改詞句，介面會提示核對可能誤辨的數字、負號及詞彙。配對測試的素材、計分規則和殘留錯誤見 [研究評測](../docs/research-evaluation.md)。

### 選用 OpenAI

將 `.env.example` 複製為私有 `.env`，設定自己取得的 key。填入正在使用的模型 ID 與允許的請求數，再明確設定 `GRAPHVOICE_AI_ENABLED=true`。建議先以 `gpt-6.2-sol`、`low` 開始檢查候選格式，研究基線可另指定同一模型、`medium` 並紀錄模型版本。需要雲端錄音轉寫時將 `GRAPHVOICE_ASR=openai`，並確認轉寫引擎具體 ID 和使用授權。啟動命令加 `--env-file .env` 才會載入檔案。API key 存在後端。

影像候選及意圖送出需工作台授權選項。外部模型只可回傳候選或白名單意圖，數值答案由本機校驗後的場景計算。語音提供者與傳輸位置會在錄音確認流程說明。研究批次可用 `--dry-run` 查配對範圍和試算。實際雲端評測需要 `--allow-cloud`、核准的請求額度和 `--max-estimated-cost`。本次完成乾跑。

## 研究與操作腳本

- `scripts.evaluate_open_materials`：下載並鎖定 Wikimedia Commons 開放授權圖，以事先寫定的答案評分條件 B。
- `scripts.voice_walkthrough`：後端執行中時，以 Meijia 合成語音走完轉寫、提問與朗讀。結果見 [操作測試紀錄](../docs/operation-test-log.md)。

## 驗證

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m ruff check app scripts tests
.venv/bin/python -m mypy app
```

[API 契約](../docs/api-contract.md) 記錄路由、場景及錯誤， [研究說明](../docs/research-evaluation.md) 記錄可重建資料的命令。場景與證據使用有上限的記憶體，模型轉寫的暫存錄音在單次請求後移除。

框內圖例具備可確認的雙色標記、文字與完整邊框時，若相鄰可見線段通過同一直線的擬合檢查，解析會保留圖例兩側的可見區間。被遮住的區間無可查值。交點可能落入遮擋處時，回覆無法確認。

直接 VLM 對照（條件 A）可用 `scripts.codex_baseline` 經 Codex CLI 執行：每張圖一次 `codex exec`，不載入使用者設定、沙箱唯讀、工作目錄只放該圖，真值只在全部預測寫入後讀取。執行前會核對資料集與 `prompts/baseline.txt` 雜湊和指定的凍結清單相同。指令與 v3 結果見 [研究評測](../docs/research-evaluation.md#2026-11-30-直接-vlm-對照條件-a)。

### 容器

`Dockerfile` 以 `python:3.13-slim` 安裝 Debian `tesseract-ocr`／`tesseract-ocr-eng`（5.5.0）與鎖定依賴，以非 root 使用者執行，健康檢查為 `/healthz`。由根目錄 `docker compose up --build -d` 啟動，見 [根 README](../README.md#用容器啟動可選)。容器內沒有 `say` 與 `whisper-cli`，`/v1/capabilities` 會回報 `speech: browser`、`transcription: unavailable`。容器內 OCR 版本與本機不同，回歸結果記錄在 [交付清單](../docs/release-checklist.md)。

重建同分布的新評測圖可用 `scripts.generate_data_v2 --suite v4`。v4 沿用 v3 的版型與拒答類別，使用獨立 seed，正式推論前須以圖像雜湊與幾何 family 檢查資料隔離。 [v4 封存結果](research/evidence/holdout-20261201-v4/report.md)

本機解析器 2.6.1 支援部分印刷格線、雙端箭頭與線尾字母。[教材版實測](../docs/research-evaluation.md#教材版實測)含取圖、隔離預測和計分指令。沿用 2.3.0 的彩線遮刻度、負號黏字及窄字辨識處理，仍使用相同校準門檻。問句先分清指定 x 和反查，讀值擾動範圍太大會回 `UNSTABLE_READ_Y`。唯讀 `GET /v1/scenes/{scene_id}/trace` 使用同一比較函式，不寫入問答。見[介面契約](../docs/api-contract.md#目前的執行介面)。

開放圖檔重播預設核對所有雜湊，遇到變更即停止。顯式選用 `scripts.evaluate_open_materials evaluate --matched-only` 才排除雜湊變動的圖並記錄原因。見[決賽版實測](../docs/research-evaluation.md#決賽版實測)。本次未啟用任何外部推論。

解析器自 2.2.0 起支援清楚的十字座標軸。兩軸在資料區內近乎垂直相交，每軸至少讀到三個線性刻度，且正負刻度推得的原點須與實際交叉處吻合。原點可共用一個 `0` 或省略標籤。若刻度、圖框或線條有疑義，系統會要求核對。`scripts.generate_data_v2 --suite v5` 可重建含十字軸、淡色格線、箭頭和負刻度的合成評測圖。 [v5 封存結果](research/evidence/holdout-20261204-v5/report.md)

內建範例的數字刻度使用 Matplotlib 隨附的 DejaVu Sans 字型；授權文件隨套件提供。範例由 Pillow 在執行時繪製。

### 離線核對決賽數據

在 backend 目錄執行 `python3 research/verify_ocr_26.py`。只需 Python 3.10 以上的標準函式庫。程式核對合成圖預測與分數檔雜湊、逐題比對得失、依原式規格重算 OpenStax 成績，並重計同圖變體。這一步不啟動推論，也不產生新的測試樣本。

[另一冊 OpenStax 教材](research/books-external/README.md)來自 Algebra and Trigonometry 1e §11.1，經 LibreTexts，CC BY 4.0，保留整圖放大三倍。取圖和計分只在研究端運作。評測摘要的 fresh-before、fresh-patch 讀取同批合成圖的兩版公開成績。詳細指令、舊版復原與限制見[複驗紀錄](../docs/research-evaluation.md#教材與新圖複驗)。

### 決賽本機驗證

[根目錄啟動器](../README.md#本機啟動)在 8101 執行本機 API，額外允許來源 http://127.0.0.1:3216。開啟後在 backend 執行 `.venv/bin/python -m scripts.voice_walkthrough --api http://127.0.0.1:8101 --output 新的輸出目錄` 可用合成語音走查。省略 --api 時沿用開發用 8100。使用展示版時請指定上述 8101。本機 Whisper 或系統朗讀不可用時停止，空逐字稿與轉寫 HTTP 錯誤列失敗。

以 `python3 research/verify_finals.py` 離線重計[補充評測](../docs/research-evaluation.md#12-月-15-日決賽追加驗證)。[兩張追加圖](research/books-final/README.md)採 OpenStax 經 LibreTexts 的 CC BY 4.0 素材，署名、篩選和轉檔方式見來源頁。圖檔與評分規格不進入工作台的問答邏輯。

## 桌面發行版

一般使用者見[桌面啟動指南](../docs/desktop.md)。維護者可參考 [.github/workflows/desktop.yml](../.github/workflows/desktop.yml)，在目標作業系統的乾淨工作區內，使用 Python 3.13 虛擬環境、CMake、原生 C++ 編譯工具、curl、Node 24、pnpm 11.16.0。從 repo 根目錄執行，以下為 POSIX 寫法。

```sh
python -m pip install -r backend/desktop/requirements.txt
(cd web && pnpm install --frozen-lockfile && NEXT_PUBLIC_GRAPHVOICE_DESKTOP=1 pnpm build)
python backend/desktop/build.py
```

建置會連網，先比對 `desktop/sources.json` 的 SHA-256，再編譯 whisper.cpp。PyInstaller 包入 tesserocr、eng、Whisper base、範例字型、靜態工作台、練習頁、第三方授權及評測摘要與清單。沒有打包逐題真值、私有教材或環境檔。先執行內建 `--check`，成功後才取用 `build/desktop/release/`。舊的建置目錄若有雜湊不符的快取，請換乾淨的 `--work` 目錄，不要跳過校驗。

桌面入口會清除繼承的 OpenAI 與 GraphVoice 設定。一般原始碼版若要在受信任的本機顯示暫存設定區，可單獨設 `GRAPHVOICE_ALLOW_SESSION_OPENAI=true` 再啟動後端，僅綁定 loopback，禁止經代理轉送。此開關預設關閉，與管理者設定 `GRAPHVOICE_AI_ENABLED` 分開。

## Vercel 網頁後端

雲端使用 `app.cloud:app` 與 [Dockerfile.vercel](Dockerfile.vercel)。一般 `app.main:app` 僅供原有本機模式。容器採 Python 3.13、Debian Tesseract 英文模型、OpenCV headless，範例字型來自 Debian [fonts-dejavu-core](https://packages.debian.org/trixie/fonts-dejavu-core)，授權隨套件保留。無本機 Whisper、ffmpeg、桌面管理路由或使用者金鑰欄位。上傳與語音資料透過同一個 HTTPS 網站，僅伺服器接觸 OpenAI 金鑰。

在 backend 目錄執行 `.venv/bin/python -m pytest -q -s tests/test_cloud.py` 可離線核對密碼、跨站拒絕、登入續期、簽章場景、換程序追問與模擬 OpenAI 請求。登入的 `GRAPHVOICE_LOGIN_TTL_SECONDS` 預設 12 小時，與場景的 `GRAPHVOICE_SESSION_TTL_SECONDS` 分開設定。容器建置、環境變數、驗證紀錄及限制見[部署說明](../docs/deployment.md)與[網頁版 API](../docs/api-contract.md#vercel-網頁版)。調整評測檔案白名單時，同步修改 `Dockerfile.vercel.dockerignore` 和根目錄 `.vercelignore`。
