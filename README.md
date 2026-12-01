# GraphVoice_AI｜視障學生數理圖表語音助手

把一張清楚的座標圖轉成可用鍵盤與繁體中文語音查詢的資料。工作台從像素讀出刻度、分離兩條彩線，再計算圖內交點、指定 x 的 y、兩線高低或斜率。每軸要通過獨立刻度核對。證據不足時，系統說明原因並提供換圖或教師核對入口。

## 本機啟動

使用 **Node.js 24、pnpm 11.16.0、Python 3.13 與 Tesseract 英文模型**。本機語音另外需要 `whisper-cli`、`ffmpeg` 和經驗證的多語 Whisper base 權重。macOS 可使用系統中文朗讀。安裝與權重核對見 [後端說明](backend/README.md)。

在兩個終端分別執行。主機只綁定 loopback。

```bash
cd backend
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100 --no-access-log
```

```bash
cd web
pnpm install --frozen-lockfile
pnpm dev
```

開啟 [本機工作台](http://127.0.0.1:3215)。安裝完成並執行過 `pnpm build` 的 Mac，也可以直接雙擊根目錄的 `開啟展示.command` 一鍵啟動。

### 用容器啟動（可選）

已安裝 Docker 時，可在根目錄一次啟動兩個服務，不需要本機 Python、Node 或 Tesseract：

```bash
docker compose up --build -d
docker compose ps        # backend、web 均顯示 healthy 後開啟工作台
docker compose down      # 結束並移除容器
```

連接埠只綁定主機 `127.0.0.1:3215`（工作台）與 `127.0.0.1:8100`（後端）。容器內 Tesseract 為 Debian 5.5.0，與本機驗證的 5.5.2 不同。容器沒有 macOS 系統朗讀與 whisper-cli，答案朗讀改由瀏覽器本機繁中語音（例如 macOS Chrome 的美佳），錄音轉寫顯示不可用，文字查詢、教師核對與評測證據不受影響。容器驗收紀錄見 [交付清單](docs/release-checklist.md)。

工作台開啟後（本機或容器相同）：選「相交的兩條直線」，試問交點、「線 A 在 x 等於負二點五時，y 是多少？」、「另一條呢？」或「x 等於 2 時，哪條線比較高？」。選「刻度不足的座標圖」可查看拒答和換圖流程。範例會產生 PNG，走與上傳相同的辨識流程。

### 可以處理的圖

- 清楚的單張 PNG／JPEG，白底，繪圖區至少約 360 × 360 像素。支援矩形圖框、有左軸與下軸的 L 型開放圖框，以及座標軸在圖內交叉的十字軸。矩形與 L 型須能讀取下側與左側數字刻度；十字軸的刻度數字貼在軸旁，正負刻度推得的原點須與交叉處一致。
- 程式合成圖之外，第三方真實教材的自動讀刻度仍有限：兩張符合範圍的開放教科書圖目前都轉教師核對（見[研究評測](docs/research-evaluation.md#2026-11-30-十字座標軸與第三方開放授權圖)）。
- 兩條顏色可分辨的連續非垂直直線。每軸需要至少三個可讀的線性刻度，支援負值、非零起點和十進位小數。查詢限於線條可見範圍。
- 教師可在原圖點選圖框角點、刻度位置與直線端點，也可用鍵盤編輯座標。核對後另建場景，答案附來源與修正紀錄。
- 朗讀由使用者主動啟動。本機轉寫使用繁中數學提示詞，逐字稿可核對和更正後再送出。語音不可用時，原圖、查詢及回答文字仍可操作。
- 在兩線共同可見範圍內，可用方向鍵沿 x 軸比較。離線雙音提示需手動開啟，可隨時停止。工作台亦可載入封存評測、消融、分母及檔案雜湊。

## 驗證與評測

- 後端在 `backend/` 執行 `.venv/bin/python -m pytest`、`.venv/bin/python -m ruff check app scripts tests` 與 `.venv/bin/python -m mypy app`。
- 前端在 `web/` 執行 `pnpm lint`、`pnpm typecheck`、`pnpm test`、`pnpm build` 與 `pnpm test:e2e`。詳見 [前端說明](web/README.md)。
- [研究評測](docs/research-evaluation.md) 有資料重建、凍結、預測及評分指令，包含以 Codex CLI 執行的直接 VLM 對照（條件 A）。上傳與推論只見圖像和題目，評分真值由研究腳本讀取。
- [作品與驗收](docs/competition.md) 保存展示、成果文件與正式交件所需的資料。
- [作品展示影片](https://youtu.be/EqlB6Ml-b4g)（YouTube，2 分 50 秒）由 [影片製作檔](video/README.md) 產生；縮圖在 `docs/delivery/youtube-thumbnail.png`。
- [2026 競賽簡章整理](docs/competition-rules.md) 記錄高中職組的報名填法、時程、交件格式及公開評分項目。

## 元件與設定

| 路徑 | 責任 | 技術 |
|---|---|---|
| `web/` | 工作台、鍵盤與語音操作、證據呈現 | Next.js、React、TypeScript |
| `backend/` | 影像／語音輸入、OCR、視覺分析、數學、短期場景與研究工具 | FastAPI、Pydantic、Tesseract、OpenCV、NumPy、Whisper |

預設本機處理。可選 OpenAI 候選、意圖、轉寫和朗讀設定見 [後端環境範例](backend/.env.example) 與 [模型說明](docs/ai-models-and-training.md)。正式環境、帳號和網路發布尚未設定。真實設定存本機 `.env`。Git 與工作邊界見 [AGENTS.md](AGENTS.md)。

## 文件索引

- [原始研究計畫](docs/original-research-plan.md) · [專案 Profile](docs/project-profile.md) · [範圍與驗收](docs/project-overview.md) · [產品規格](docs/product-spec.md)
- [架構](docs/architecture.md) · [技術設計](docs/technical-design.md) · [API 契約](docs/api-contract.md) · [無障礙與語音](docs/accessibility-ux.md)
- [外部整合](docs/integrations.md) · [資料生命週期](docs/data-and-storage.md) · [安全與隱私](docs/security-and-privacy.md)
- [任務路線圖](docs/implementation-roadmap.md) · [交付清單](docs/release-checklist.md) · [操作測試紀錄](docs/operation-test-log.md) · [學生學習與貢獻](docs/student-learning-and-integrity.md) · [學生實作紀錄](docs/student-work-log.md) · [主辦資格確認信草稿](docs/organizer-eligibility-inquiry.md) · [作品影片製作檔](video/README.md)

原始研究計畫 SHA-256 `af4611bbda686780fd5905233cea9afce0b6fe52a9436162f0687824c298cbab`。
