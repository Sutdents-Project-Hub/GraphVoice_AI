# GraphVoice 網頁版部署

**狀態（2026-12-17）**　已部署至 Vercel 專案 `graphvoice-ai`，已連結 GitHub `Sutdents-Project-Hub/GraphVoice_AI`，push 到 `main` 自動發布正式網址，其他分支產生 Preview。正式網址 <https://graphvoice-ai.vercel.app>。Preview 與正式網址均以真實 OpenAI 實測，結果見下方「Vercel 實測」。尚未驗證：現場麥克風收音、螢幕閱讀器（VoiceOver／NVDA）、多人同時使用、回復版本。建立、發布、變更環境與回復版本均須另行授權。

## 一個專案、一個 HTTPS 網址

根目錄 [vercel.json](../vercel.json) 採 [Vercel Services](https://vercel.com/docs/services) 的 `services` 設定。前後端一起建置及回復版本。瀏覽器只送同源請求。

| 設定 | 用途與官方依據 |
|---|---|
| `services.web.root`、`framework` | 從 `web/` 建置 Next.js，使用既有 pnpm 鎖檔。[Service 欄位](https://vercel.com/docs/services/config-reference)及[套件管理](https://vercel.com/docs/package-managers) |
| `services.backend.root`、`runtime`、`entrypoint` | 從 `backend/` 使用 [Container Runtime](https://vercel.com/docs/functions/runtimes/container) 建置 [Dockerfile.vercel](../backend/Dockerfile.vercel)，以非 root 使用者運行 FastAPI `app.cloud:app`。監聽容器內預設 80 或平台指定的 `PORT`。 |
| `publishContainerImages` | 關閉額外發布映像，只隨部署封裝。見[官方 schema](https://openapi.vercel.sh/vercel.json) 的 `properties.services.additionalProperties.properties.publishContainerImages`。 |
| `rewrites` | [依順序比對，原路徑保留](https://vercel.com/docs/services/routing)。先將 `/api/(.*)` 交給後端，再由 Web 接其餘路徑。API 不會經過 Next 代理，因此 FastAPI 也獨立驗證。 |
| `web/proxy.ts` | [Next.js 16 Proxy](https://nextjs.org/docs/app/api-reference/file-conventions/proxy) 在伺服器驗章，放行密碼頁與所需靜態檔。避免由 middleware 呼叫[僅限函式的 binding](https://vercel.com/docs/services/bindings)。 |
| `.vercelignore`、`backend/Dockerfile.vercel.dockerignore` | [Vercel 上傳白名單](https://vercel.com/docs/deployments/vercel-ignore)與 [Docker 建置範圍](https://docs.docker.com/build/concepts/context/#dockerignore-files)。只交付所需程式、設定、意圖提示及已選定的評測摘要和清單。調整評測來源時一併更新兩份檔案。 |

選容器可直接安裝 Debian Tesseract、英文模型、DejaVu Sans 及 OpenCV headless，沿用本機的 CLI 辨識流程。一般 [Python Runtime](https://vercel.com/docs/functions/runtimes/python) 有 500 MB 未壓縮套件限制，另需處理原生 OCR 與字型，這次未部署測試該選項。容器依[映像限制](https://vercel.com/docs/container-registry/limits-and-pricing)驗收。

Services、Container Runtime 官方均列全方案 Beta。這兩項功能本身不要求升級。須再核對 [Hobby 適用條件](https://vercel.com/docs/plans/hobby)與 [Git 權限](https://vercel.com/docs/git#using-hobby-teams)。Hobby 不支援從 GitHub 組織的私有庫部署。未核對目標團隊、儲存庫可見性或部署資格，不自行變更可見性或方案。

## 環境變數

由管理者在 [Project Settings → Environment Variables](https://vercel.com/docs/environment-variables) 分別設定 Preview 與 Production。各環境採不同密碼與簽章金鑰，變更後需重新部署。服務共用專案環境，只有伺服器端程式可讀取秘密。禁止將秘密設為公開變數、放進映像、紀錄、瀏覽器或範例。

| 名稱 | 用途 |
|---|---|
| `GRAPHVOICE_PASSWORD` | 必填。管理者須使用至少 16 個隨機字元或 4 個獨立隨機單字。避免班級名稱、生日或固定句子。程式拒絕空白密碼，隨機性由管理者確認。 |
| `GRAPHVOICE_SIGNING_KEY` | 必填，使用獨立且高熵的隨機字串，至少 32 bytes。Next 伺服器與 FastAPI 驗章須一致。 |
| `OPENAI_API_KEY` | OpenAI 語音與意圖必填，僅 FastAPI 使用。缺少時使用文字與規則查詢。 |
| `GRAPHVOICE_LOGIN_TTL_SECONDS` | 登入有效期，預設 43200 秒（12 小時）。選用 1–9 位十進位正整數，不加前導零，格式不符沿用預設。 |
| `GRAPHVOICE_SESSION_TTL_SECONDS` | 場景有效期，預設 1800 秒，限制在 1–1800 秒。自第一次讀圖開始，登入續期與教師核對均不延長。 |
| `GRAPHVOICE_ASR_MODEL` | 選用，預設 [gpt-transcribe](https://developers.openai.com/api/docs/guides/speech-to-text)，錄音使用 `languages[]=zh-tw`。 |
| `GRAPHVOICE_TTS_MODEL` | 選用，預設 [gpt-4o-mini-tts](https://developers.openai.com/api/docs/guides/text-to-speech)，使用 coral、台灣國語指示與 WAV。 |
| `GRAPHVOICE_OPENAI_MODEL`、`GRAPHVOICE_OPENAI_REASONING_EFFORT` | 選用，預設 gpt-5.4-mini、推理強度 low。只透過 [Responses 結構化輸出](https://developers.openai.com/api/docs/guides/structured-outputs)解析候選意圖。 |

[OpenAI 停用公告](https://developers.openai.com/api/docs/deprecations)列出既有朗讀模型預定於 2027-01-06 停用。若跨期使用，須先驗證替代模型及音訊協定。停用後雲端朗讀會回 503，網頁改用裝置上的繁中語音，裝置沒有該語音時只留文字答案。Realtime API 需另行調整介接。

不要在 Vercel 設定本機或桌面旗標。離線開發沿用 `app.main:app`，在 web 目錄以 `GRAPHVOICE_LOCAL_DEV=1 pnpm dev` 啟動。若使用本機正式建置，建置與啟動均須帶此旗標。本機 Web Dockerfile 已內設此旗標，只適用 loopback。雲端後端無開發旁路。

## 登入續期與密碼防猜

Next.js 頁面與 FastAPI 請求通過驗證且剩餘時間少於登入有效期的一半時，重新簽發完整期限的 cookie。同次登入的隨機識別碼維持不變，未到期的圖表與回答可繼續追問。逾期後需重新解鎖與上傳。新版 cookie 格式與舊版不相容。輪換簽章金鑰可使所有既有 cookie 及簽章資料失效。

同一來源 IP 在同一程序 60 秒內連續輸錯 20 次，後續嘗試在本視窗結束前回 429。整班常共用同一個 NAT 出口，此門檻容許多人同時輸錯，仍可能連帶影響同網路的其他使用者。成功解鎖會重設該來源的計數。多實例或重啟後無法保證一致。

**選用，尚未驗證**　可在 [Vercel Firewall 的 WAF Rate Limiting](https://vercel.com/docs/vercel-firewall/vercel-waf/rate-limiting) 為方法 POST 且路徑等於 `/api/unlock` 的請求建立規則，依來源 IP 計數。先確認班級同時登入的流量再設門檻。預設匹配請求也包含成功登入，平台分區計數。規則不套用到語音、讀圖或問答。

## 建立與發布

1. 先確認專案已有完整的 `web/app/unlock/` 頁面、對應工作台和後端變更。檢查待部署的版本、檔案授權及白名單，排除個資、私有教材、金鑰和研究真值。
2. 經授權後，按 [Vercel Git 匯入流程](https://vercel.com/docs/git)建立單一專案，Root Directory 選 repository 根目錄。依 [Services 設定指南](https://vercel.com/kb/guide/vercel-services)確認 Framework Preset 為 Services，維持各服務自行建置，不覆蓋成單一 Next.js 或 FastAPI 專案。確認 Node.js 24 及 pnpm 版本與 manifest 相符。
3. 填妥上述環境設定。匯入可能立即觸發部署，操作前確認發布授權及 production branch。先在獲准的 [Preview](https://vercel.com/docs/deployments/environments) 使用合成圖驗收。外部推論需另有授權。
4. 無 cookie 開首頁應導向 `/unlock`，直接取 `/api/v1/examples` 應為 401。錯誤密碼應為 403，正確密碼送至 `POST /api/unlock` 應解鎖回 204。確認容器收到的 [Host](https://vercel.com/docs/headers/request-headers#host) 等於瀏覽器公開網域（含非預設埠），Origin 等於 HTTPS 加該 Host。確認容器收到 [`x-vercel-forwarded-for`](https://vercel.com/docs/headers/request-headers#x-vercel-forwarded-for)，且不同來源可分別計數。只核對是否符合，不記錄 IP、密碼或 cookie。若 Host 不符，先停止發布並核對路由，現階段不採用 `x-forwarded-host`。若缺少來源標頭，連線端可能是共用代理，登入限制會波及其他使用者。
5. 解鎖後上傳相交圖、查交點和指定 x，再問「另一條呢？」。核對教師模式、遮罩、走勢、清除與過期處理。檢查瀏覽器只連同源 API，頁面與回應均無秘密。
6. 另獲授權後驗收真實轉寫、逐字稿確認、台灣口吻朗讀、停止及無語音時的鍵盤操作。保留匿名結果與版本，不保存原始敏感輸入。確認後才依 [Production 發布流程](https://vercel.com/docs/deployments/promoting-a-deployment)發布，重新走查正式 HTTPS 網址。

## Vercel 實測（2026-12-17）

由 Claude（AI）以 `vercel curl` 及 Playwright Chromium 測試，非人工驗收。

- **建置**：Vercel 的 buildah 不支援在 `**` 之後逐檔放回深層路徑，第一次建置因此缺少 `research/evidence` 而失敗（未上線）。`backend/Dockerfile.vercel.dockerignore` 改為放回整個 `research/evidence` 目錄，實際上傳範圍仍由 `.vercelignore` 逐檔限定。
- **上傳白名單**：Vercel 逐層判斷資料夾時不帶結尾斜線，`evidence/**` 會直接略過整個子資料夾，例外規則不會生效，正式網址的評測面板因此空白。`.vercelignore` 改為逐層放回各評測資料夾，只上傳 23 個摘要與清單檔；以 `ignore` 套件模擬逐層走訪核對。
- **部署保護**：專案的 Vercel Authentication 改為只保護 Preview。正式網址公開，只靠網站密碼保護；Preview 需 Vercel 帳號或 `vercel curl`。
- **密碼與路由**（Preview 與正式網址）：未登入 `/` 307 至 `/unlock`，未登入 API 401，錯誤密碼 403，正確密碼 204 並設定 `__Host-graphvoice`。帶公開網域 Origin 的 POST 通過同源檢查，代表容器收到的 Host 等於公開網域。網址不含密碼。`x-vercel-forwarded-for` 未直接觀察，跨來源分別計數尚未驗證。
- **真實 OpenAI**：讀圖約 3 秒；「兩條上升的直線」交點約 (0.85, 0.46)，「藍紫線與橘線」交點約 (1.77, −0.61)、x=1.5 時線 A 約 −0.44、追問「另一條呢？」線 B 約 −0.73，六個範例問題均有答案；「刻度不足」範例拒答並要求教師核對；無關問題回覆支援範圍。朗讀回 200 `audio/wav`（約 5.6 秒）。以 macOS 合成語音當模擬麥克風錄音，轉寫後帶入問題欄可正確回答。
- **修正**：同一段錄音曾被轉成簡體（「线A」），問句解析只認繁體線名。轉寫結果改經 `traditional_glyphs` 換成繁體常用字形，部署後同段錄音連續 3 次均為繁體。
- **後續修正**：問句可用顏色指線（「橘線」「藍紫線」「藍色那條」），只在剛好一條線色相符合時採用，見[產品規格](product-spec.md)。按「換一張圖」清除時曾出現一次「無法確認分析服務是否也已刪除暫存」提示（重試 4 次未重現）；網頁版伺服器不保存圖表，已改為網頁版不顯示此提示，本機與桌面版照舊。

## 摸圖練習發布前檢查（2026-12-31）

由 Claude（AI）執行，非人工驗收。

- **Preview**：提交 f56b873 建置成功。未登入時 `/`、`/touch`、`/sheets/cross.svg` 回 307 至 `/unlock`，`/api/v1/examples` 回 401。未用真實密碼登入 Preview。
- **登入後流程**：在本機以臨時密碼組合正式建置的 Next.js、`app.cloud:app` 與 HTTPS 同源入口。Chrome 以合成影片當鏡頭，從首頁走到答對。上傳內建範例圖後可開始練習並取得凸線圖，非圖板的照片回 422 並說明原因。瀏覽器只連同源網址，手部模型也由本站提供。
- **尚未驗證**：真實鏡頭、手機、正式網址登入後的摸圖流程，以及真人使用。

## 回復版本（尚未驗證）

從專案 Overview 的 Production Deployment 選 [Instant Rollback](https://vercel.com/docs/instant-rollback)，確認網域、上個可用版本和授權後才執行。Hobby 只能選上一個正式部署。回復後前後端一起切換，先前部署使用當時的環境，須再次核對秘密是否仍有效、密碼保護及核心查圖流程。切勿回復到缺少保護或已撤銷憑證的版本。若無可用版本，改用既有桌面版備援。恢復自動指派正式網域需另行確認並推廣修正版本。

## 限制與本機證據

- [Vercel Functions](https://vercel.com/docs/functions/limitations) 預設單次請求與非串流回應限制 4.5 MB。應用的圖片 multipart 上限為 4,000,000 bytes，瀏覽器目標 3,900,000 bytes。必要時等比例縮圖，優先無損 PNG，仍過大才改 JPEG。壓縮可能損失細刻度，核對以實際送出的像素為準。錄音最長 30 秒。
- 容器可能冷啟動或換機。密碼防猜計數只在單程序記憶體，跨機及重啟不可靠。場景及問答使用簽章資料，無資料庫。刪除及有效期限制見[安全文件](security-and-privacy.md)。
- Codex 在本機以 `docker build -f backend/Dockerfile.vercel -t graphvoice-web-check backend` 的等價暫用標籤建置。Linux arm64，`docker image inspect` 的 Size 為 153,137,212 bytes。容器內 Python 3.13.18、Tesseract 5.5.0、OpenCV 5.1.0，無 whisper-cli 或 ffmpeg。讀取 23 個摘要與清單檔，載入 10 組圖表評測。
- 本機 Chrome 透過暫用 HTTPS 入口，呼叫實際 `web/lib/api.ts` 與限 1 vCPU、2 GB 的後端容器。合成 crossing 圖交點約 (0.36, 0.32)，x=2 時 A 約 1.42、追問 B 約 −0.22，取得 11 個走勢點及一張遮罩。另將同一張 PNG 尾端補零至 4,612,930 bytes，瀏覽器重編碼後送出 30,696 bytes multipart，回 ready。此例只測傳輸，不能代表照片壓縮後的正確率。
- 在 `backend/` 執行 `.venv/bin/python -m pytest -q -s tests/test_cloud.py` 可重跑 7 項雲端 API 測試。其中 `test_fresh_process_followup` 換新 Python 程序回覆追問。語音和意圖僅測 HTTP mock，真實模型為 NOT_RUN。
- 本機正式建置的 Next 伺服器接受 FastAPI 簽發的 cookie，首頁回 200。無 cookie 或竄改時回 307 至 `/unlock`。整合密碼頁後，Codex 以本機 HTTPS 同源入口連接正式建置的 Next.js 與上述後端容器，Chrome 在 1440 和 390 CSS px 均實測錯誤密碼回 403、解鎖回 204，清除 cookie 後送出問題回 401 並導回可操作的密碼頁。
- 同一走查中，「兩條上升的直線」和「藍紫線與橘線」的交點各約為 (0.85, 0.46) 和 (1.77, −0.61)。後者自由輸入「如果 x 等於 1.5，線 A 的 y 是多少？」得到約 −0.44，追問「另一條呢？」得到線 B 約 −0.73。後端送出已簽署的答案文字，由測試用 HTTP mock 代替 OpenAI 回傳 WAV，瀏覽器開始播放。未測真實音質。
- 2026-12-17 Codex 在隨機 loopback 埠跑 Chrome 回歸測試。一般模式透過 `GRAPHVOICE_TEST_PORT` 新啟動 Next.js 開發服務，`GRAPHVOICE_TEST_DEMO=1` 模式用 `GRAPHVOICE_TEST_BASE_URL` 連線到本機正式建置。均另接桌面靜態匯出與 HTTPS 整合站，Playwright 各通過 33 項，包含三種模式的重錄確認、密碼表單與四種寬度的版面。測試入口詳見[前端說明](../web/README.md#避開-docker-佔用的埠)。
- 2026-12-17 本機 HTTPS 測試以 120 秒登入期限和測試用短效簽章觸發續期。Next.js 與 FastAPI 都能接收對方續發的 cookie，兩張新增範例在續期前查值、續期後追問另一條線均成功。Chrome 另驗證無金鑰時錄音與朗讀按鈕停用、續期後仍能追問，以及移除 cookie 後 401 導回密碼頁。未解鎖的 `/_next/image` 回 307。此測試以本機服務模擬路由，未驗證平台標頭。
- [官方 schema](https://openapi.vercel.sh/vercel.json) 宣告 Draft 04，部分欄位使用新版關鍵字，例如 `exclusiveMinimum`。Python jsonschema 與 Ajv 的 schema 自檢未通過。採 Ajv 6.15.0 關閉 schema 自檢，直接將未修改的官方 schema 套用至專案 `vercel.json`，結果通過，加入不支援的 service 欄位作負對照時被拒絕。這只驗證本機設定資料，尚未驗證 Vercel 實際建置、服務路由、容器架構與平台權限。
