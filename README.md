# GraphVoice_AI｜視障學生數理圖表語音助手

把一張清楚的座標圖轉成可用鍵盤與繁體中文語音查詢的資料。工作台從像素讀出刻度、分離兩條彩線，再計算圖內交點或指定 x 的 y。每軸要通過獨立刻度核對。證據不足時，系統說明原因並提供換圖或教師核對入口。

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

開啟 [本機工作台](http://127.0.0.1:3215)。選「相交的兩條直線」，查交點，再輸入「線 A 在 x 等於負二點五時，y 是多少？」和「另一條呢？」。選「刻度不足的座標圖」可以核對系統的拒答和換圖流程。範例會產生 PNG，走與上傳相同的辨識流程。

### 可以處理的圖

- 清楚的單張 PNG／JPEG，白底、完整矩形圖框、下側與左側數字刻度，圖框至少約 360 × 360 像素。
- 兩條顏色可分辨的連續非垂直直線。每軸需要至少三個可讀的線性刻度，支援負值、非零起點和十進位小數。查詢限於線條可見範圍。
- 教師可依原圖手動核對圖框、刻度及線上像素位置。核對後另建場景，答案附來源與修正紀錄。
- 朗讀由使用者主動啟動。錄音轉寫後可改逐字稿再送出問題。語音不可用時，原圖、查詢及回答文字仍可操作。

## 驗證與評測

- 後端在 `backend/` 執行 `.venv/bin/python -m pytest`、`.venv/bin/python -m ruff check app scripts tests` 與 `.venv/bin/python -m mypy app`。
- 前端在 `web/` 執行 `pnpm lint`、`pnpm typecheck`、`pnpm test`、`pnpm build` 與 `pnpm test:e2e`。詳見 [前端說明](web/README.md)。
- [研究評測](docs/research-evaluation.md) 有資料重建、凍結、預測及評分指令。上傳與推論只見圖像和題目，評分真值由研究腳本讀取。
- [作品與驗收](docs/competition.md) 保存展示、成果文件與正式交件所需的資料。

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
- [任務路線圖](docs/implementation-roadmap.md) · [交付清單](docs/release-checklist.md) · [學生學習與貢獻](docs/student-learning-and-integrity.md)

原始研究計畫 SHA-256 `af4611bbda686780fd5905233cea9afce0b6fe52a9436162f0687824c298cbab`。
