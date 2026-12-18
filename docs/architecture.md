# 系統架構與元件邊界

## 架構原則

- Repository 預設為單一 Git repository，只有根目錄可擁有 `.git/`。
- `web/`、`app/`、`cms/`、`backend/`、`worker/` 等 component 本身就是 framework root；manifest 與 lockfile 直接位於該目錄。
- 不建立 project-name 或 framework-name wrapper。跨 component 共用程式碼只有在至少兩個真實使用者存在時才放入 `packages/`。
- 未指定技術時採公司基線：Node.js 24 LTS、TypeScript、pnpm、Next.js、React Native with Expo、Payload CMS、NestJS 與 PostgreSQL。
- 學生因競賽、既有 starter、硬體、授權或團隊能力採不同技術時，以核准 Profile 記錄的選型為準。
- 本機 Docker Compose project 固定為 `graphvoice_ai`。
- 主要 Compose 檔明確設定頂層 `name: graphvoice_ai`，service 使用責任角色且原則上不設定 `container_name`。



## 已核准元件

- `web/`：Web 前端；framework=`Next.js`；package_manager=`pnpm`；technology_source=`specified`。
- `backend/`：後端／API；framework=`FastAPI`；package_manager=`pip`；technology_source=`specified`。

## 結構例外

無；使用公司固定 component root。

## 跨元件與信任邊界

- UI 可見性不是授權；秘密、資料庫、重要外部 API 與高風險操作由可信任的 backend／platform 邊界持有。
- 新增 component、改變 framework／runtime／package manager、移動責任或建立新的外部服務前，先更新本文件與 Profile 並取得批准。

## 專案限制

- 2026-12-01 23:59:59 報名截止；12/11 初賽、12/19 決賽；按真實完成狀態交件
- 本機 P0 已實作，網路部署及遠端 Git 操作需獨立授權。
- P0 每軸至少三個可讀刻度、兩條不同色連續非垂直直線、線性數值軸
- Python AI/CV/數值運算採 FastAPI，避免跨語言搬移算法；前端採公司 Next.js 基準
- AI 訓練與推論不得使用中國或中資來源模型或介接工具；逐項核對來源
- 自動與教師模式分開，禁止測試真值洩漏、硬編答案或捏造實驗；揭露 AI 與指導者貢獻
- 不蒐集真實學生個資或上傳敏感教材；第三方 API 需核對條款、來源與費用

## GraphVoice_AI 實際設計決策
詳細資料流、演算法、目錄及模組邊界見 [technical-design.md](technical-design.md)；[api-contract.md](api-contract.md) 為介面契約，[product-spec.md](product-spec.md) 為驗收契約。Web 擁有操作、錄音、無障礙狀態與證據呈現；backend 擁有驗證、模型 adapter、場景、數學與評測工具。選 FastAPI 是影像/數學 Python 生態和期限需求的技術例外，不是結構例外；Next.js、Node 24 LTS、pnpm 維持公司基線。實際依賴固定在 `web/pnpm-lock.yaml` 與 `backend/requirements.lock`。
本機 loopback 執行，開發與容器用 Web 3215、後端 8100。Mac 展示版用 127.0.0.1 的 3216、8101，單獨啟動本機語音服務並關閉雲端選項，無正式部署、database、worker、CMS、硬體或登入。根目錄 `compose.yaml`（project `graphvoice_ai`，service `backend`、`web`）提供可選的本機容器啟動，連接埠只綁定主機 loopback，後端容器唯讀並以非 root 執行；容器內沒有 macOS 系統朗讀與 whisper-cli，朗讀改用瀏覽器本機語音、錄音轉寫回報 unavailable。所有上傳與模型秘密由 backend 管理；原圖與評分真值隔離，教師校正另建 scene。未核准 production topology，若日後使用 Coolify 才按根規則獨立 Dockerfile Resource 部署，不直接以本機 Compose 當 production。

### 決賽版資料邊界

工作台以同分頁的場景識別碼取得[唯讀走勢](api-contract.md#目前的執行介面)。後端共用已校驗場景與數學引擎，前端只安排聲音、文字與圖上位置。探索和問答的紀錄互相獨立。[離線數學實驗](delivery/graph-lab.html)在瀏覽器本機繪圖，使用者手動轉交 PNG。網站版與桌面版以 `web/public/practice.html` 提供同一頁（內容由前端測試核對一致）。工作台沒有讀取練習答案、手算文字或教師測試檔的路徑。

## 桌面版

桌面版沿用 web 和 backend 的邊界。Next.js 匯出靜態工作台，由 Python 啟動器與 FastAPI 共用隨機的 127.0.0.1 埠。只接受本次 Host，檢查 Origin 與跨站來源。無請求 30 分鐘或使用者主動結束時停止。OCR 改由內建 tesserocr 呼叫 Tesseract，錄音由瀏覽器轉 WAV 再交給本機 whisper.cpp。數學和拒答規則共用，舊封存分數不代表新執行環境的準確率。

## Vercel 網頁版（已實作，雲端尚未驗證）

[部署契約](deployment.md)指定一個 Vercel Services 專案。根層依序將 `/api/*` 送至 Container Runtime 內的 FastAPI，其他路徑交給 Next.js。Web 代理在伺服器驗證頁面 cookie，FastAPI 在讀取 body 前獨立檢查同源與授權。兩端依同一登入期限與簽章格式續期，保留登入識別碼。場景和回答簽章綁定此識別碼，場景期限另計。網頁版不掛載本機金鑰設定、系統語音安裝或關機操作。桌面 v2.8.0 保持既有發行狀態。

`backend/app/cloud.py` 與本機 API 共用校準、圖像分析、教師核對、數學與語音介接。雲端資料只在請求內處理，瀏覽器分頁攜回簽章場景和回答，跨程序可以還原同圖追問。原圖與遮罩由分頁保管。僅密碼防猜與當下工作併發保護使用程序內狀態。沒有新增資料庫或外部檔案儲存。

OpenAI 金鑰由後端讀取。錄音與朗讀僅走 OpenAI，讀圖保留容器內 Tesseract、OpenCV 和數學引擎。問句先套用規則；規則看不懂或認為缺資訊時，才向 OpenAI 要候選意圖，並由 `check_ai_intent` 對照問句核對 x、負號與線名。模型不能直接提供答案。詳見[網頁 API](api-contract.md#vercel-網頁版)及[安全邊界](security-and-privacy.md#網頁版信任邊界)。
