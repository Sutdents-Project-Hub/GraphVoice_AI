# GraphVoice_AI 工作台

Next.js、React、TypeScript。負責單張圖表上傳、鍵盤問答、軸域與線名、錄音確認、可編輯逐字稿、朗讀、教師核對、點圖標定與研究證據檢視。FastAPI 提供可驗證場景，前端呈現同一筆 API 計算及品質證據。

先依 [後端說明](../backend/README.md) 啟動 `127.0.0.1:8100`，再使用 Node.js 24 與 pnpm 11.16.0 執行。

```bash
pnpm install --frozen-lockfile
GRAPHVOICE_LOCAL_DEV=1 pnpm dev
```

本機直連模式限 loopback，建置與啟動都需設定 `GRAPHVOICE_LOCAL_DEV=1`。已完成本機建置時可用 `GRAPHVOICE_LOCAL_DEV=1 pnpm start`。此模式直接開首頁，不驗證網站密碼。Vercel 請勿設定此旗標，正式建置使用 `pnpm build`，從 `/unlock` 解鎖並透過同源 `/api` 讀圖、提問及使用 OpenAI 語音。詳見[部署說明](../docs/deployment.md)。

本機直連時 `NEXT_PUBLIC_API_BASE_URL` 預設 `http://127.0.0.1:8100`。自行變更埠時，也須在後端設定對應的單一 loopback 來源。瀏覽器支援麥克風的條件下，選擇錄音時才請求裝置權限。瀏覽器錄音結果在選擇轉寫前留在該頁面。

## 工作台功能

- 首頁只用座標圖示意提問方式，可直接選擇檔案或前往原有範例。工作台用文字和圖示區分檢查通過、需要核對及無法解析。
- 數值答案以等寬字顯示，敏感度範圍與證據摘要可直接閱讀。展開「查看證據編號」可追查來源。圖面刻度以無填色細框標示（OCR 讀值在滑鼠提示與證據表），擬合線採墨色虛線。
- 教師核對可選擇圖框角點、x/y 軸刻度及兩線端點，再於原圖點選，將位置換算成原圖像素。圖框位置四捨五入到整數；刻度及線段端點保留小數精度。數值欄位仍可用鍵盤編輯，刻度數值由教師輸入，送出前須說明原因並明確確認。校正後以新場景保存，證據區顯示實際回傳的修正稽核紀錄。
- 圖面疊加提供圖框、OCR 刻度候選、擬合線與端點、最新答案與敏感度範圍四個開關。未由 API 提供的證據不會由前端推測補上。
- 問答可使用比較指定 x 的兩線高低、比較斜率及查座標軸交點。只有 ready 場景顯示問答。題例依圖內範圍產生，選題後可修改，Enter 送出，Shift + Enter 換行。最新答案附計算說明，較早的問答收合，本頁最多留 30 則。
- `app/trace.tsx` 從 `GET /v1/scenes/{scene_id}/trace` 一次讀取最長共同可見段的 11 個內點，不會改變追問脈絡。用方向鍵或按鈕移動，也可展開完整文字。自動掃描與手動步進雙音分開啟用，以 Web Audio API 本機發聲。高低不明處靜音。Esc 停止走勢或答案朗讀，切到背景時停止走勢。
- 「封存評測與消融證據」展開時讀取 `GET /v1/evaluation-summary`，先比較 2.5.1 與 2.6.1 在同一批新合成圖的結果，再顯示各版封存分母、條件結果、檔案雜湊、模型來源及 ASR 資料。`NOT_RUN` 計數仍顯示未提供，不視為零。API 失敗可重試。

```bash
pnpm lint
pnpm typecheck
pnpm test
GRAPHVOICE_LOCAL_DEV=1 pnpm build
GRAPHVOICE_LOCAL_DEV=1 pnpm test:e2e
```

在前後端都啟動時，`node e2e/verify-practice.mjs` 會以本機 Chrome 匯出並驗證 25 組練習圖及其錯刻度對照。若加上開放教材圖檔資料夾參數，則核對兩張圖的雜湊，先自動解題，再清空預填刻度、重播教師取點，分別核對來源和答案。可執行 `node e2e/verify-practice.mjs ../backend/research/generated/textbook-demo`。詳見[研究評測](../docs/research-evaluation.md#決賽版實測)。

Playwright 測試使用本機 Google Chrome，並連到已啟動的 FastAPI，依序執行（所有測試共用同一個後端）。`e2e/operation-walkthrough.spec.ts` 為只用鍵盤、200% 縮放與無障礙樹的操作走查；若 3215 已有服務（例如 `docker compose up` 啟動的容器）會直接沿用。本機朗讀案例用模擬的系統語音、WAV 回應及瀏覽器本機繁中語音檢查播放、停止與音調互斥，數學結果仍來自 live backend。桌面專用案例需以 `GRAPHVOICE_TEST_DESKTOP_URL` 指定本機桌面入口，未提供時會跳過。必須使用真實 API 回應，不以固定假答案代替數學或評測資料。P1 驗收曾涵蓋非整數視窗縮放下點圖後提交校正、教師稽核、三種新查詢、逐步探索、答案朗讀／音調互斥、評測摘要和展開面板的 320px axe 檢查。

`e2e/visual-quality.spec.ts` 以 1440、1024、768 和 390 CSS px 走查選圖、解析、回答、教師核對、證據、評測、清除對話框與拒答。每次執行會在 `test-results/visual/` 保存截圖。其他端對端測試涵蓋 320 CSS px、200% 縮放、鍵盤操作及 axe。真人螢幕閱讀器與視障學生驗收請參考 [無障礙驗證](../docs/accessibility-ux.md)。

API 型別由 Pydantic OpenAPI 生成。更新後端契約後，在此目錄執行 `pnpm generate:api` 並檢查 `lib/openapi.ts` 的差異。瀏覽器測試環境與限制見 [無障礙驗證](../docs/accessibility-ux.md)。編譯產物、瀏覽器測試產物及環境設定均可在本機重建。

### 避開 Docker 佔用的埠

若 Docker 已佔用 3215 或 8100，另選兩個空閒的 loopback 埠。下例使用 3298 和 8198，可替換為當下可用的埠號。在兩個終端分別由專案根目錄執行。

```bash
cd backend
GRAPHVOICE_ALLOWED_ORIGIN=http://127.0.0.1:3298 .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8198 --no-access-log
```

```bash
cd web
GRAPHVOICE_LOCAL_DEV=1 GRAPHVOICE_TEST_PORT=3298 NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:8198 pnpm test:e2e
```

- 未指定時沿用 3215，非 CI 環境可重用既有服務。指定 `GRAPHVOICE_TEST_PORT` 時，Playwright 會直接啟動該埠的 Next.js 開發服務，若已佔用就停止測試。也可用 `GRAPHVOICE_TEST_BASE_URL` 指定完整本機 HTTP 來源（含埠號，無結尾斜線），其優先於埠號。
- `GRAPHVOICE_TEST_DEMO=1` 只連接已啟動的服務，預設 3216 與 8101。改埠時請同步設定 `GRAPHVOICE_TEST_BASE_URL`、`NEXT_PUBLIC_API_BASE_URL`、後端允許的來源，以及前端建置時的 API 網址。3216 的內建展示入口固定連到 8101。
- 桌面測試使用 `GRAPHVOICE_TEST_DESKTOP_URL`。雲端語音介面測試需另啟使用臨時密碼的本機 HTTPS 整合站，`GRAPHVOICE_TEST_HOSTED_URL` 僅接受 `https://127.0.0.1` 加埠號，`GRAPHVOICE_TEST_PASSWORD` 僅供本次測試登入。測試用合成錄音與攔截的轉寫回應，禁用 trace。不要填正式密碼或金鑰。缺少對應入口時，專屬案例會標示略過。

### Mac 展示與輔助操作

在安裝完成的 Mac 建置後由根目錄啟動 `./開啟展示.command --serve`，另在 web 執行 `GRAPHVOICE_LOCAL_DEV=1 GRAPHVOICE_TEST_DEMO=1 pnpm test:e2e`。此模式使用已啟動的 3216 和 8101。用 localhost:3216 開啟時會先導向 127.0.0.1。只有 `http://127.0.0.1:3216` 這個來源固定連到本機 8101，其他來源沿用 NEXT_PUBLIC_API_BASE_URL 或 8100。一般測試預設仍用 3215。

本機網頁與桌面版使用本機 Whisper，重錄後須重新勾選確認。朗讀優先使用系統語音，無法播放時尋找瀏覽器本機繁中語音。雲端網頁版使用 OpenAI，朗讀失敗時改用裝置上的繁中語音，停止錄音後由使用者按「確認並轉成文字」送出，不需另勾選。清空逐字稿可留在原欄位重打。拒答時圖名連結原因，聽圖載入失敗可從同一標題重試。詳見[操作驗收](../docs/operation-test-log.md#12-月-15-日整合驗收)。

## 桌面工作台

`NEXT_PUBLIC_GRAPHVOICE_DESKTOP=1 pnpm build` 會靜態匯出至 `out/`，配合[桌面入口](../backend/desktop/launch.py)以相同來源請求 API。不要將金鑰放在任何 `NEXT_PUBLIC_*` 變數。一般版請移除這個開關後重新建置再啟動。桌面版確認錄音後以 OfflineAudioContext 轉 16 kHz 單聲道 PCM16 WAV，朗讀只選本機繁中語音。

`session_openai` 能力與本機網址檢查皆通過，才呈現「OpenAI 設定（選用）」。分頁只保留隨機識別碼、設定代號與額度狀態。圖片、意圖分別逐次同意。操作與限制見[桌面指南](../docs/desktop.md)。

## 摸圖練習頁

`/touch` 的測試在 `e2e/touch.spec.ts`。`e2e/touch-read.spec.ts` 需要本機後端。鏡頭流程用合成影片代替真人，影片產生方式見[說明](../backend/research/finger_video/README.md)：

```bash
GRAPHVOICE_LOCAL_DEV=1 GRAPHVOICE_HAND_VIDEO=/path/clip.mjpeg pnpm exec playwright test e2e/touch-camera.spec.ts
```

沒有指定影片時，這項測試會略過。
