# 操作測試紀錄

2026-11-30，macOS 26.4（Apple Silicon）、Chrome 158、Python 3.13.3、Tesseract 5.5.2、whisper.cpp 1.9.1（多語 base）、系統語音 Meijia（zh-TW）。執行者：**Claude Code（Anthropic，AI）以自動化方式操作**，連線本機真實 FastAPI 與 Next.js 正式版，沒有使用假的模型回應。這些不是螢幕閱讀器實機、真人發音或視障使用者測試。

## 無障礙操作（A01–A08）

| 項目 | 怎麼測 | 結果 |
|---|---|---|
| A01–A03 只用鍵盤 | Playwright 只送出 Tab、Enter 與文字輸入：選「相交的兩條直線」、問交點、問「線 A 在 x 等於負二點五時，y 是多少？」、追問「另一條呢？」 | 通過。焦點外框 3 px 可見；無障礙樹讀得到線 A、線 B 與可見範圍；追問正確切換到線 B |
| A05 朗讀停止 | 既有 e2e：朗讀中開啟雙音提示會停止朗讀 | 通過 |
| A06 拒答後換圖 | 「刻度不足的座標圖」拒答 → 清除（確認框預設焦點在「保留圖表」）→ 重新選範例 | 通過 |
| A07 200% 縮放 | 720 × 450 CSS px、裝置像素比 2（等同 1440 × 900 螢幕放大 200%）：載入範例、提問、教師核對、評測表 | 通過。各步驟都沒有水平捲動，焦點可見，axe 無嚴重或重大問題 |
| A07 顏色非唯一提示 | 讀無障礙樹與線條清單文字 | 通過。線名、品質狀態與拒答原因都有文字 |
| A04、A08 | 既有 e2e：麥克風拒絕、API 斷線、錄音取消與更正 | 通過 |

完整瀏覽器測試 12/12 通過（`web/e2e/workbench.spec.ts` 9 項、`web/e2e/operation-walkthrough.spec.ts` 3 項），連跑兩次結果相同。

測試過程發現兩個測試本身的問題並已修正：鍵盤走查把頁面本體誤當成已找到按鈕；兩個測試檔同時執行時占滿後端「同時解析 2 張」的上限，工作台正確顯示「服務正在處理其他請求，請稍後重試」，因此 Playwright 改為依序執行。

## 介面改版後的版面與操作檢查（2026-12-01）

介面改為方格紙與藍黑墨水風格後，由 Claude Code（AI）在本機 Chrome 連線真實 FastAPI 重跑：

- 改版前用同一支版面檢查量到的問題：768／390px 有孤字（「讀值」「個」「程。」單獨成行），390／768px 教師核對的數字欄位被截斷。
- 改版後 `visual-quality.spec.ts` 在 1440、1024、768、390px 共 36 個畫面狀態 **0 問題**；完整 Playwright **16/16 通過**（含鍵盤、200% 縮放、320px、axe 無嚴重或重大問題）。Vitest 7/7、ESLint、TypeScript、production build 通過。
- 逐張檢視截圖後另外修正：刻度辨識框旁重複顯示的讀值（改為滑鼠提示，數值仍在證據表）、長截圖露出的「跳到主要內容」、答案卡標籤與底色太接近、比較範圍出現「-0」、沿 x 軸探索的位置顯示 1.18356164 這種長小數（改為取到小數第 2 位，兩端往可見範圍內側取整）。

## 語音全流程

`backend/scripts/voice_walkthrough.py`：Meijia 合成 6 句問題 → `/v1/transcriptions`（本機 Whisper）→ 不更正逐字稿直接提問 → `/v1/speech` 朗讀答案。

| 說的話 | 轉寫結果 | 第一次 | 修正後 |
|---|---|---|---|
| 兩條線在哪裡相交？ | 兩條線在哪裡相交? | 交點 (0.36, 0.32) | 同左 |
| 線 A 在 x 等於負二點五時，y 是多少？ | 線 A在 x等於負 2.50, y是多少? | y 約 -1.6 | 同左 |
| 另一條呢？ | 另一條呢。 | 線 B 的 y 約 1.27 | 同左 |
| x 等於 2 時，哪條線比較高？ | x等於兩時,那條線比較高。 | 線 A 較高 | 同左 |
| 哪條線比較陡？ | 那條線比較**抖**。 | **不支援**（沒有給錯誤數字） | 正確比較斜率 |
| 請概述這張圖。 | 請**蓋數**這張圖。 | 正確概述 | 同左 |

第一次 5/6 直接答對；把「陡」的同音轉寫「抖」加入斜率問句後，6/6 直接答對，6/6 朗讀成功。逐字轉寫（忽略標點）完全相同 2/6，其餘為同音字或數字格式差異，仍需提醒使用者核對逐字稿。第一次紀錄的 `transcript_exact` 連標點都比對，數值偏低，以修正後的比對為準。 [第一次](../backend/research/evidence/voice-walkthrough-20261130-initial/summary.json) · [修正後](../backend/research/evidence/voice-walkthrough-20261130-after-fix/summary.json)

### 模擬使用者聲音（2026-12-01）

為了影片，把美佳的音高與共振峰降到 0.8 倍當作「提問者」，同一支腳本加上 `--user-pitch 0.8 --save-audio` 重跑。6 句中 5 句不更正就答對，6/6 朗讀成功；「哪條線比較陡？」被聽成「哪條線比較多？」，系統回覆不支援，沒有給出數字。「多」太常見，沒有加進斜率問句，改用逐字稿更正流程處理；更正後正確回答線 A 較陡。另試過 0.78、0.84、0.9 倍，0.84 與 0.9 倍會把「x 等於 2 時」聽成「x 等於兩十」，系統回覆超出可見範圍，也沒有給錯數字。 [證據](../backend/research/evidence/voice-walkthrough-20261201-user-voice/summary.json) · [音檔](delivery/video-kit/audio/)

## 未完成

- **實體喇叭播放、麥克風收音**：以 `say` 從 MacBook 喇叭播放、ffmpeg 從內建麥克風錄音，兩次錄音都只有約 -41.5 dB 的底噪，與完全不播放時相同。可能是終端機沒有麥克風權限或音訊路由問題，這次沒有得到可用的錄音，因此沒有實體收音結果。
- **螢幕閱讀器實機（VoiceOver、NVDA）**：VoiceOver 未開放 AppleScript 控制，本次只檢查瀏覽器提供給螢幕閱讀器的無障礙樹，沒有實際以 VoiceOver／NVDA 朗讀操作。
- **視障或低視能使用者**：沒有進行，也不作使用成效主張。

## 重建

```bash
# web/（需先啟動後端 127.0.0.1:8100）
pnpm test:e2e
# backend/（需先啟動後端）
.venv/bin/python -m scripts.voice_walkthrough --output research/runs/voice-walkthrough-<日期>
```

## 決賽版操作實測

2026-12-13，Codex 在 macOS 26.4、Chrome 159.0.8154.59、Node 24.16.0、pnpm 11.16.0 下操作本機正式建置。Next.js 3215 與 FastAPI 8100 只開放本機，視覺與意圖雲端服務關閉。

| 測試 | 可核對的結果 |
|---|---|
| `web/` 的 `pnpm test:e2e` | 18/18 通過，無跳過。涵蓋鍵盤、200% 放大、320 px、axe 重大及嚴重問題檢查、教師核對、清除、朗讀與雙音互斥。1440、1024、768、390 px 的各 9 個畫面狀態均過版面檢查。先前 390 px 的證據行孤字已修正。 |
| [新增端對端案例](../web/e2e/finals.spec.ts) | 反查不顯示座標。聽走勢、Esc、方向鍵、展開 11 點後，沒有額外問答請求。追問另一條沿用 x=2，再換線指定 x=3。以同一檔名分別上傳正常和錯刻度圖，後者顯示 x 刻度矛盾並隱藏舊答案。練習文字檔可下載，換截距清空表單。 |
| `node e2e/verify-practice.mjs` | Chrome 下載 a、b 各 −2 到 2 的 25 組練習圖，使用同一檔名上傳本機 API。每張各問交點及 x=0 時 A、B 的值，75/75 題兩軸絕對誤差均小於 0.1。每張對照圖把中央 x 刻度 0 印為 1，25/25 張回 `X_TICK_RESIDUAL` 且未通過校驗。只代表這個字型和版型。 |
| `node e2e/verify-practice.mjs "$IMAGE_DIR"` | 兩張開放教材自動解析均未開放問答。用教師表單重播原圖取點、按 Enter 問題，6/6 題符合原規格且顯示教師來源，清除回 204。[詳見教師模擬](research-evaluation.md#決賽版實測)。 |
| `backend/` 的 `.venv/bin/python -m scripts.voice_walkthrough --output "$OUT"` | 系統美佳合成六句，Whisper 轉寫後不更正，逐字一致 2/6、有回覆 6/6、成功取得朗讀 WAV 6/6。例如「陡」轉成「抖」，「概述」轉成「蓋數」。[逐句紀錄](../backend/research/evidence/voice-walkthrough-20261213/summary.json)可核對數字及追問。 |

複評後修正澄清用語，指定 y 反查 x 才提示反查。若同問兩條線，提示選一條或改問高低。輸入分數時提示用整數或小數。另重跑 `pnpm test:e2e e2e/finals.spec.ts` 2/2 通過，包含輸入「線 A 在 x=1 和線 B 呢」與「線A在x為1/2時」的顯示及朗讀文字檢查。前述 18/18 為修詞前的完整跑測。

測試檔的欄位填寫、聲音及按鍵由程式執行。沒有以真人聲音測試，沒有驗證實體喇叭、麥克風或 VoiceOver／NVDA 的實際報讀順序。axe 檢查不能代替視障學生使用回饋。

## 教材版操作實測

2026-12-13，解析器 2.5.0，本機 Chrome 正式版、FastAPI、外部推論關閉，Codex 執行。壓縮與解析失敗另見[教材版實測](research-evaluation.md#教材版實測)。

- `pnpm test:e2e` 18/18，含 320px、200% 縮放、鍵盤、清除、焦點、走勢、錯刻度與 axe。Vitest 8/8、lint、typecheck 通過。
- `node e2e/verify-practice.mjs ../backend/research/generated/textbook-demo` 用相同檔名從上傳入口讀兩張教材，Enter 提問。自動模式各 3/3。再以教師表單清空預填刻度、填入之前取點重播，教師模式另各 3/3。核對每題來源、數值或無交點及清除回 204。教師模式是模擬，未計入自動結果。
- 另以 Meijia 合成兩圖各三題，經 TestClient 送往本機 Whisper，再把實際逐字稿直接送問答與朗讀，無原文回填。原題[答對 4/6](../backend/research/evidence/books-20261213/open/voice.json)。兩次把「3 時」轉成 30，兩次均回可查範圍。見此失敗後改用[短問句](../backend/research/evidence/books-20261213/open/short.json)，同題答對 6/6。忽略部分空白標點後逐字吻合各為 0/6、2/6。兩組 12/12 回傳可解碼、有時長的 WAV。語音模型和設定相同，只有說法變動，不能主張模型變好。
- 這是單一合成音色的小樣本。沒有實體麥克風、人工聽辨、VoiceOver、NVDA 或視障參與者驗收。操作時仍應先確認逐字稿。

在已取得展示圖與本機語音模型的 macOS，從 `backend/` 重跑兩組語音。每次執行會在測試結束時清除場景及暫存音檔。

```bash
export PYTHONPATH=. GRAPHVOICE_AI_ENABLED=false GRAPHVOICE_REQUEST_BUDGET=0
export GRAPHVOICE_ASR=local_whisper GRAPHVOICE_TTS=system
.venv/bin/python research/books-independent/voice.py
.venv/bin/python research/books-independent/voice.py --short
```

### 2.5.1 複評後重測

重新執行上方 Chrome 流程，完整 18/18。原圖自動及教師輸入各 6/6，全部確認來源與答案。後端 178/178，Ruff、mypy 通過。縮圖與壓縮另見[修補版實測](research-evaluation.md#251-複評後回歸)。

同一環境重跑合成語音。[原題 4/6](../backend/research/evidence/books-20261213/patch/open/voice.json)與[短問句 6/6](../backend/research/evidence/books-20261213/patch/open/short.json)，逐字稿、回傳值、語音長度與 2.5.0 記錄一致。

### 2.6.1 本機回歸

2026-12-13，Codex 重跑 `python -m pytest -q -p no:cacheprovider` 189/189，一則 Starlette TestClient 棄用提醒。Ruff、mypy 通過。前端沿用現有正式建置，未修改介面。以 `pnpm start` 和本機 FastAPI 執行 `node e2e/verify-practice.mjs ../backend/research/generated/textbook-demo`。兩張原圖自動與教師模式各 6/6。第一張交點約 (2, 4)，第二張回報無可見交點。教師輸入為自動化模擬。

接著 `pnpm test:e2e` 18/18，涵蓋實際上傳、追問、鍵盤、停止音調、320 px 和 200% 縮放等檢查。axe 只涵蓋測試指定的頁面狀態。本輪未測實體麥克風、讀屏、真人或重跑合成語音，先前語音數字保留於各自版本。教材離線實驗見[複驗](research-evaluation.md#教材與新圖複驗)。

#### 只讀評分後的摘要修正

工作台與決賽講稿改為 20261228 的 fresh-before、fresh-patch 同批比較。重新執行後端 pytest 190/190，包含資料指紋不同不得展示新版對照。Ruff、mypy、pip check 和 git diff --check 通過。前端重跑 pnpm lint、typecheck、test（8/8）、build，啟動此次正式建置重跑完整 pnpm test:e2e（18/18）。新增 Chrome 檢查在 320 px 展開面板確認 2.5.1 到 2.6.1 的答對題數 69/120 到 78/120、錯答 0、未答 42、範圍外安全拒答 12/12，並通過該頁 axe 檢查。此修正沒有改動解析器，未再作模擬評分。

### 12 月 15 日整合驗收

Codex 在裝有依賴及權重的 Mac 執行 `./開啟展示.command --check` 與 `--serve`，展示版 3216/8101 和既有 Docker 3215/8100 並存。測試期間重複啟動會提示埠已使用。此處驗證的是本機正式建置，未重建舊容器。

- backend 執行 Ruff、mypy、pytest，195 項通過，一則 Starlette 測試用戶端棄用警告。兩個語音測試以模擬回應驗證空白逐字稿和轉寫服務錯誤不會拿原句補答。舊版測試腳本曾有此替代路徑，歷史紀錄保留原狀。
- web 執行 pnpm lint、typecheck、test（8/8）、build 與 `GRAPHVOICE_TEST_DEMO=1 pnpm test:e2e`（Chrome 19/19）。含鍵盤、200% 縮放、axe、320px 重錄確認與逐字稿編輯、拒答說明、聽圖失敗焦點、教師核對、清除與追問。版面測試檢查 390、768、1024、1440px。重錄測試使用合成音訊與模擬轉寫，只驗證介面。
- 另測 localhost:3216 會先導至 127.0.0.1:3216。以 Chrome 的音訊串流送入 Meijia 合成的負小數問句，經 MediaRecorder、手動確認介面和真實本機 Whisper，取得「線 A在 x等於負 2.50, y是多少?」。直接帶入後答 y 約 −1.6，進入朗讀狀態再按 Esc 停止。未使用真人麥克風，沒有測量音量。
- 在 backend 執行 `.venv/bin/python -m scripts.voice_walkthrough --api http://127.0.0.1:8101 --output 新的輸出目錄`。單一合成音色六句，忽略空格和部分標點後逐字相同 2/6，直接用逐字稿獲回答 6/6，產生非空 WAV 6/6。[逐句紀錄](../backend/research/evidence/finals-20261215/voice.json)保留「抖」、「蓋數」等誤辨。獲回答不等於辨識正確。對不具本機轉寫的容器執行時，腳本會停止。
- 離線教學包及觸覺圖卡在 Chrome 320、390、1024px 無整頁水平溢出，表格可個別橫捲。空白列印版分別為 12 和 2 頁 A4。圖板預設題 a = −1、b = 1，離線出題頁算出 (2, 0)。印刷、組裝、真人操作、實體麥克風、VoiceOver／NVDA 與視障學生試用仍未驗收。

### 教學分冊例題核對

2026-12-15，Codex 以 `4cd4389` 的[出題頁](delivery/graph-lab.html#tactile)在離線 Chrome 下載三組正常與錯刻度 PNG。使用 FastAPI TestClient 送到 `POST /v1/scenes`，對可問的場景查詢交點、單線讀值、追問、斜率及聽圖取樣。以下為講義示範用的本機估計值。

| 截距 a、b | 手算交點 | 正常圖交點估計 | 中央刻度 0 改印成 1 |
|---|---|---|---|
| −1、1 | (2, 0) | (2, 0) | X_TICK_RESIDUAL |
| 0、2 | (2, 1) | (2, 1.01) | X_TICK_RESIDUAL |
| −2、1 | (3, −0.5) | (3, −0.5) | X_TICK_RESIDUAL |

第一組線 A 在 x = 4 手算為 1，本機約 1.01。兩線手算一樣陡，辨識後擾動範圍重疊，系統無法可靠排名。另核對內建相交圖約 (0.36, 0.32)，x = −2.5 先查 A 再追問 B，依序約 −1.60 和 1.27。回傳的查值擾動為 64 組，交點為 256 組。

三冊按 A4 輸出，學生 14 頁、教師 18 頁、圖卡 8 頁。逐頁轉圖檢視，從 PDF 抽出前兩冊的 14 道練習比對題文。這次只核對課堂案例和電子檔，未計入教材評測，尚未實體試印、組裝或帶班驗收。

## 2026-12-15 桌面版

- Codex 在 Apple Silicon 本機使用 Python 3.13，執行 Ruff、mypy、pytest（246 項通過，Starlette TestClient 棄用警告一則），前端 ESLint、TypeScript、Vitest（14 項通過）和 Next 靜態匯出。桌面建置通過封裝後 `--check`、臨時簽章驗證和 `hdiutil verify`。
- 以打包後的 .app 提供單一隨機本機網址，將 Playwright 的 baseURL 和 NEXT_PUBLIC_API_BASE_URL 同指此網址，在隔離副本放入相同出題頁。Chrome 20 項通過，包含練習圖、刻度拒答、鍵盤、200% 縮放、320px 設定區、四種寬度的版面檢查及分頁清除。首次副本漏放練習頁，另一項測試誤讀收合說明文字，補檔並改為精確檢查可見狀態後全套重跑。
- 瀏覽器的錄音控制案例使用合成音軌和模擬轉寫回應。打包自測另行把靜音 WAV 交給真實本機 Whisper，驗證能載入並執行，不評斷辨識率。OpenAI 以離線契約與無效佔位字串驗證設定，不做付費請求。無實體麥克風、真人讀屏或學生試用的新增證據。
- 第一輪遠端 Apple Silicon 轉寫未通過。桌面版後續調整執行緒和靜音回退，維持 90 秒逾時。不同平台建置結果查 [Desktop 工作流程](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/actions/workflows/desktop.yml)。建置機自測不等同於在學校設備從網路下載、通過校方簽章政策並實際上課。

## 2026-12-16 桌面首次設定與語音安裝

由 AI（Codex）在 Apple Silicon Mac 執行工程驗證，未使用真實金鑰、未呼叫 OpenAI，沒有新增真人讀屏或學生試用證據。

- 先前首次設定與語音檢查在同日通過後端 256 項測試，開發版、展示版各 26 項 Chrome 測試，桌面版設定 7 項。Chrome 實際列出美佳。模擬空白語音清單後，點擊按鈕並核對系統程序，確認 macOS 系統設定開啟。未下載新語音。
- 審查修正後，`pytest -q` 262 項通過，Starlette TestClient 棄用警告一則。Ruff 與 mypy 通過。新增檢查涵蓋三種缺少標頭、同時請求、逾時後再次要求，以及提權腳本固定內容。系統命令以模擬程序測試。
- 前端 `pnpm lint`、`pnpm typecheck`、`pnpm test`（14 項）與 `pnpm build` 通過。`GRAPHVOICE_TEST_DEMO=1 pnpm test:e2e` 26 項通過。語音情境模擬本機清單與系統回應，檢查等候期間鍵盤焦點、重複按鍵、拒絕、逾時提示及跳過。
- 原有 Docker 占用預設埠，開發版改以暫存 Playwright 設定使用 3217 和 8102。首次在暫存目錄啟動時 pnpm 依賴檢查失敗，改從 web 執行 `pnpm test:e2e`，26 項通過。桌面版 `NEXT_PUBLIC_GRAPHVOICE_DESKTOP=1 pnpm build` 通過，在暫存目錄用 launch.py、靜態匯出及本機語音工具執行 `openai.spec.ts`，7 項通過。另以 `backend/desktop/build.py` 完成 Apple Silicon 封裝、臨時簽章驗證、程式 `--check` 與 `hdiutil verify`。
- Windows 封裝的 `--check` 已加入 PowerShell ParseInput 語法檢查，兩段指令只當作資料解析。Windows 語法檢查、UAC 拒絕、安裝、斷網、重新開啟後的語音偵測與 Linux 實機均尚未驗證。
