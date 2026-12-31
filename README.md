# GraphVoice_AI｜視障學生數理圖表語音助手

把一張清楚的座標圖轉成可用鍵盤與繁體中文語音查詢的資料。工作台從像素讀出刻度、分離兩條彩線，再計算圖內交點、指定 x 的 y、兩線高低或斜率。每軸要通過獨立刻度核對。證據不足時，系統說明原因並提供換圖或教師核對入口。

## 學生快速啟動

到 [GitHub Releases](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/releases/latest) 的 **Assets** 選一個檔案。工作台會在預設瀏覽器開啟，內建 OCR、語音轉寫和練習出題頁。無需另外安裝 Docker、Python、Node 或填入 API 金鑰。

| 電腦 | 下載與啟動 |
| --- | --- |
| Windows x64 | 雙擊 `GraphVoice-Windows-x64.exe`，保留啟動視窗 |
| Mac（macOS 15 起） | M 系列選 `GraphVoice-macOS-AppleSilicon.dmg`，Intel 選 `GraphVoice-macOS-Intel.dmg`，開啟後拖到「應用程式」 |
| Linux x64（以 Ubuntu 24.04 建置） | 在下載目錄執行 `chmod +x GraphVoice-Linux-x64.run && ./GraphVoice-Linux-x64.run` |

桌面版第一頁可試聽本機台灣中文語音，也可設定 OpenAI API 金鑰。兩項互不相依，按「先不用，直接開始」即可離線使用。缺少語音時請看[系統語音設定](docs/desktop.md#台灣中文語音檢查)。進入工作台後選「相交的兩條直線」，問「交點在哪裡？」。用完請按頁尾「結束程式」。桌面版未經 Apple 公證或 Windows 發行者簽署，學校電腦可能限制啟動。請先看[課前檢查、簽章說明與選用 OpenAI 設定](docs/desktop.md)。原有開發版和容器啟動方式保留。

## 決賽教學與演練

- [90 分鐘課堂流程](docs/lesson-plan.md)：先介紹專案，老師直接示範一次，再搭配講義第 3–12 頁講技術，最後分組換題與互講。附各題答案要點與課前準備。
- [課堂示範影片](docs/delivery/GraphVoice_AI-課堂示範.mp4)（另有[字幕檔](docs/delivery/GraphVoice_AI-課堂示範.srt)）：現行版工作台的完整操作，學生可課後自行觀看；也可作為現場設備出問題時的備援。
- [教師詳解](output/pdf/GraphVoice_AI-教師詳解.pdf)共 18 頁。先看第 15 頁的 90 分鐘課表，再跟學生一起翻第 1–14 頁。末三頁有手算與實測對照、答辯題和課堂評量。
- [學生講義](output/pdf/GraphVoice_AI-學生講義.pdf)共 14 頁，每人一份。先試問內建圖，再學刻度換算、聯立方程式與拒答判斷，最後換題並口頭解說一分鐘。
- [重點圖卡](output/pdf/GraphVoice_AI-重點圖卡.pdf)共 8 頁，A4 單面印。第 1–6 頁裁成 12 張複習卡，推算後再發。第 7 頁整張做觸覺圖板，第 8 頁剪成一對找錯卡。開啟[同題練習](docs/delivery/graph-lab.html#tactile)取得上傳用 PNG。
- 舊版[教學包](docs/delivery/classroom.pdf)和[圖板](docs/delivery/tactile.pdf)保留供版本比對。[離線表單](docs/delivery/classroom.html)可用代號記錄實測。舊講義第 4、12 頁把單線查值的擾動組數誤寫成 256，請以新版第 8 頁為準，查值為 64 組，交點為 256 組。
- [專案介紹書](docs/delivery/project-book/GraphVoice_專案介紹書.pdf)（17 頁，圖解問題、架構、讀圖管線、計算與拒答、評測、安全與限制）與[評審問答準備](docs/delivery/finals-qa/GraphVoice_評審問答準備.pdf)（33 題，含建議回答、別這樣說、可能追問與必背數字）。兩份都是 AI 依 repo 文件與程式整理並經另一個 AI 審查；問答裡的〔方括號〕要由學生換成自己真實做過的事。
- [決賽攤位講稿](docs/finals-booth-script.md)（5 分鐘主線，邊 Demo 邊講解，只點內建範例、不需評審動手，操作已在正式網址實測）、[現場流程與匿名規則](docs/competition.md)及[12 月 15 日追加驗證](docs/research-evaluation.md#12-月-15-日決賽追加驗證)。海報與面板沿用 2.6.1 封存。密格線修正改善一張舊圖的兩個變體，另兩張新教材六題均需核對，請勿保證任意教材都能自動回答。

## 網頁版（已部署）

正式網址：<https://graphvoice-ai.vercel.app>（需展示密碼）。同一個 Vercel 專案提供 Next.js 工作台與 FastAPI。先輸入展示密碼，通過後才能讀圖及提問。管理者只在 Vercel 伺服器端設定 `GRAPHVOICE_PASSWORD`、`GRAPHVOICE_SIGNING_KEY` 與 `OPENAI_API_KEY`。建置、驗收、限制和回復版本見[部署說明](docs/deployment.md)。

登入預設有效 12 小時。通過驗證時若剩不到一半會自動續期，可用 `GRAPHVOICE_LOGIN_TTL_SECONDS` 調整。每張圖預設自上傳起保留 30 分鐘，登入續期不延長圖表期限。

每段錄音最長 30 秒。圖片上傳請求含表單資料上限為 4 MB（4,000,000 bytes），瀏覽器會視需要先縮圖或壓縮。請保留原圖，方便核對刻度。桌面版 v2.8.0 仍可離線使用。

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
GRAPHVOICE_LOCAL_DEV=1 pnpm dev
```

以上開啟[開發工作台](http://127.0.0.1:3215)。本機直連 FastAPI 的模式限 loopback，會略過網站密碼。若要改用正式建置，請依序執行 `GRAPHVOICE_LOCAL_DEV=1 pnpm build` 和 `GRAPHVOICE_LOCAL_DEV=1 pnpm start`。Vercel 請勿設定此旗標。

**Mac 本機展示**。安裝後端後，在 web 目錄執行 `GRAPHVOICE_LOCAL_DEV=1 pnpm build`。回根目錄雙擊 `開啟展示.command`，腳本會自動設定 `GRAPHVOICE_LOCAL_DEV=1` 並開啟[展示工作台](http://127.0.0.1:3216)，API 為 127.0.0.1:8101。保留終端視窗，結束按 Control-C。可與 Docker 並存。這個腳本關閉外部服務。備妥語音工具後，工作台可用本機 Whisper 轉寫及系統朗讀。每次錄音都要勾選確認才能送出，重錄後須重新確認。更新網頁後請重新建置。

排練前可執行 `./開啟展示.command --check`，確認 OCR、轉寫與朗讀元件後退出。使用 `--serve` 保持服務而不開瀏覽器。兩者都無法代替現場試音。

### 用容器啟動（可選）

已安裝 Docker 時，可在根目錄一次啟動兩個服務，不需要本機 Python、Node 或 Tesseract：

```bash
docker compose up --build -d
docker compose ps        # backend、web 均顯示 healthy 後開啟工作台
docker compose down      # 結束並移除容器
```

連接埠只綁定主機 `127.0.0.1:3215`（工作台）與 `127.0.0.1:8100`（後端）。容器內 Tesseract 為 Debian 5.5.0，與本機驗證的 5.5.2 不同。本機容器沒有 Whisper 和系統朗讀工具，轉寫停用，朗讀可使用瀏覽器提供的本機繁中語音。容器驗收紀錄見 [交付清單](docs/release-checklist.md)。

### 網頁工作台操作

1. 啟用密碼保護時，在 `/unlock` 輸入工作台密碼。網頁版不需輸入 API 金鑰。
2. 上傳 PNG、JPEG，或選「相交的兩條直線」、「非零起點的座標圖」、「兩條上升的直線」或「藍紫線與橘線」。範例會產生 PNG，與上傳圖片走相同的辨識流程。選「刻度不足的座標圖」或「印錯一個刻度的座標圖」可查看拒答原因；後者只把 x 軸中間的 0 印成 1，會被第三刻度驗算擋下。
3. 讀圖完成後，焦點移到圖名。依序查看圖框、軸刻度、獨立驗算與直線估計式。選「直接提問」，輸入「x 等於 1.5 時線 B 的 y 是多少？」再按 Enter。也能選範例問句，修改後再送出。
4. 查值後可追問「另一條呢？」或展開「這個答案怎麼算？」。選「前往聽圖」連播走勢或按方向鍵逐點比較。Esc 停止朗讀或走勢。
5. 換圖時選圖名旁的「換一張圖」，確認清除後重新選圖。頁尾「教師與研究」提供核對、圖表證據與封存評測。

雲端網頁版錄音確認送出後由 OpenAI 轉寫，選擇朗讀時由 OpenAI 合成答案語音。規則看不懂的口語或有錯字的問句，會請 OpenAI 判讀意思，再由程式核對線名與 x，答案數字仍由數學引擎計算。請勿提供個資或敏感教材。逐字稿可先更正再帶入問題欄。

### 可以處理的圖

- 清楚的單張 PNG／JPEG，白底，繪圖區至少約 360 × 360 像素。支援矩形圖框、有左軸與下軸的 L 型開放圖框，以及座標軸在圖內交叉的十字軸。矩形與 L 型須能讀取下側與左側數字刻度；十字軸的刻度數字貼在軸旁，正負刻度推得的原點須與交叉處一致。
- [2.6.1 教材與新圖實測](docs/research-evaluation.md#教材與新圖複驗)。兩張 Matematica C3 原圖自動答對 6/6，追加縮放與壓縮答對 30/36。另一冊 OpenStax 首測五張全拒答，改善後同圖有四張通過交點及查值。全新合成圖答對 78/120，錯答 0，仍有 42 題未答。請保留原圖，避免壓縮、裁掉刻度或遮住原點。

- 兩條顏色可分辨的連續非垂直直線。每軸需要至少三個可讀的線性刻度，支援負值、非零起點和十進位小數。查詢限於線條可見範圍。
- 教師可在原圖點選圖框角點、刻度位置與直線端點，也可用鍵盤編輯座標。核對後另建場景，答案附來源與修正紀錄。
- 朗讀由使用者主動啟動。桌面版本機轉寫使用繁中數學提示詞，逐字稿可核對和更正後再送出。語音不可用時，原圖、查詢及回答文字仍可操作。
- 在兩線共同可見範圍內，可用方向鍵沿 x 軸比較。離線雙音提示需手動開啟，可隨時停止。工作台亦可載入封存評測、消融、分母及檔案雜湊。

### 上傳開放教材

使用「從裝置選擇圖片」上傳 `backend/research/generated/textbook-demo/open-001.png`，問「線 A 在 x=1.5 時，y 是多少？」再查交點。換 `open-002.png` 比較。兩張都要看見「自動解析模式」。若此機沒有圖檔，在 `backend/` 執行 `.venv/bin/python -m scripts.evaluate_open_materials demo --output research/generated/textbook-demo`。下載需網路，程式會核對疊白底後的 PNG 雜湊，拒絕覆寫資料夾。原圖與[展示流程](docs/competition.md#實際教材示範)均可離線使用。

兩圖為 Dimitrios Vrettos 的 [fig005](https://commons.wikimedia.org/wiki/File:Algebra1_stm_fig005_car.svg) 與 [fig006](https://commons.wikimedia.org/wiki/File:Algebra1_stm_fig006_car.svg)，採 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)，Wikimedia Commons 轉圖後疊白底。OpenStax 經 LibreTexts 的 [例題](backend/research/books-independent/README.md)及[習題](backend/research/books-transfer/README.md)依頁面標示採 CC BY 4.0，測試用整圖等比例放大三倍。原始教材圖不納入版本控制。
## 決賽試用

雙擊 `開啟展示.command` 後，先選「相交的兩條直線」。可用「直接提問」跳到輸入框，Enter 送出，Shift + Enter 換行。查「線 A 在 x=2 時，y 是多少？」後，選「前往聽圖」再按「聽兩線走勢」。先 A 後 B，越高代表 y 越大。按 Esc 停止，再問「另一條呢？」仍會沿用上一題的 x。指定 y 反查 x 會請你重述。工作台只對通過檢查的圖開放提問。

若想自己出題，網站首頁範例下方有「開啟出題頁（新分頁）」（`/practice.html`），也可直接用瀏覽器開 [離線數學實驗](docs/delivery/graph-lab.html)，兩者內容相同。選兩個截距，手算交點，再上傳正常圖。清除後換上只改錯一個刻度的圖。練習紀錄自行填寫、另存本機。參考[三分鐘演練](docs/competition.md#三分鐘展示)與[決賽版實測](docs/research-evaluation.md#決賽版實測)，留意教材辨識限制。

## 摸圖練習

網頁版登入後按首頁的「開始摸圖練習」，本機開啟[摸圖練習頁](http://127.0.0.1:3215/touch)。桌面版 v2.8.0 尚未收錄。學生用手摸 A4 凸線圖找兩條線的交點，鏡頭看圖上的標記和食指位置，教練依反應換教法，學生確認前不說答案。

1. 按「列印凸線圖」，用 A4、100% 比例印出（版面已設定橫式），再做成凸線，例如膨脹紙或貼線。
2. 鏡頭由上往下拍，左右兩側的黑色標記都要入鏡，圖的下方留一個手掌的空間。
3. 按「開始練習」，食指放在左下角的圓圈上停一秒，聽到「找到手指了」再往右摸。
4. 走偏時會聽到方向音，沒有幫助就換口頭提示、拆小題或回起點，都無效才請老師。找到後按「我找到了」或 Enter。

沒有鏡頭時按「沒有鏡頭，用觸控練習」，摸到第一條線是低音，第二條是高音。鏡頭中途失效也會自動改用觸控。影像只在瀏覽器內處理，不上傳、不儲存。

老師可以自己出題。「上傳函數圖」會先核對刻度和線條，有疑問就圈出位置、不出題。「拍繩子圖板」用紅、藍兩條繩子（直徑 7.7 mm 以下）擺在印出的空白圖板上，拍一張就能練習。

目前只用合成影片和合成照片驗證，沒有真人或視障學生試用。結果與限制見[鏡頭流程](backend/research/finger_video/README.md)、[手指定位](backend/research/finger/README.md)、[讀圖核對](backend/research/redraw/README.md)與[繩子圖板](backend/research/board/README.md)。

## 驗證與評測

- 後端在 `backend/` 執行 `.venv/bin/python -m pytest`、`.venv/bin/python -m ruff check app scripts tests` 與 `.venv/bin/python -m mypy app`。
- 前端在 `web/` 執行 `pnpm lint`、`pnpm typecheck`、`pnpm test` 與 `pnpm build` 檢查網頁版。本機 FastAPI 啟動後執行 `GRAPHVOICE_LOCAL_DEV=1 pnpm test:e2e`。測試已啟動的 Mac 展示時用 `GRAPHVOICE_LOCAL_DEV=1 GRAPHVOICE_TEST_DEMO=1 pnpm test:e2e`。Docker 佔用預設埠時，請參照[改用其他測試埠](web/README.md#避開-docker-佔用的埠)。
- [研究評測](docs/research-evaluation.md) 有資料重建、凍結、預測及評分指令，包含以 Codex CLI 執行的直接 VLM 對照（條件 A）。上傳與推論只見圖像和題目，評分真值由研究腳本讀取。
- [作品與驗收](docs/competition.md) 保存展示、成果文件與正式交件所需的資料。
- [作品展示影片](https://youtu.be/EqlB6Ml-b4g)（YouTube，2 分 50 秒）由 [影片製作檔](video/README.md) 產生；縮圖在 `docs/delivery/youtube-thumbnail.png`。
- [2026 競賽簡章整理](docs/competition-rules.md) 記錄高中職組的報名填法、時程、交件格式及公開評分項目。

## 元件與設定

| 路徑 | 責任 | 技術 |
|---|---|---|
| `web/` | 工作台、鍵盤與語音操作、證據呈現 | Next.js、React、TypeScript |
| `backend/` | 影像／語音輸入、OCR、視覺分析、數學、短期場景與研究工具 | FastAPI、Pydantic、Tesseract、OpenCV、NumPy、Whisper |

本機後端選用的 OpenAI 候選、意圖、轉寫和朗讀設定見[後端環境範例](backend/.env.example)與[模型說明](docs/ai-models-and-training.md)。網頁版使用[部署說明](docs/deployment.md)列出的伺服器環境變數。Git 與工作邊界見 [AGENTS.md](AGENTS.md)。

## 文件索引

- [原始研究計畫](docs/original-research-plan.md) · [專案 Profile](docs/project-profile.md) · [範圍與驗收](docs/project-overview.md) · [產品規格](docs/product-spec.md)
- [架構](docs/architecture.md) · [技術設計](docs/technical-design.md) · [API 契約](docs/api-contract.md) · [無障礙與語音](docs/accessibility-ux.md)
- [外部整合](docs/integrations.md) · [資料生命週期](docs/data-and-storage.md) · [安全與隱私](docs/security-and-privacy.md)
- [任務路線圖](docs/implementation-roadmap.md) · [交付清單](docs/release-checklist.md) · [操作測試紀錄](docs/operation-test-log.md) · [學生學習與貢獻](docs/student-learning-and-integrity.md) · [學生實作紀錄](docs/student-work-log.md) · [主辦資格確認信草稿](docs/organizer-eligibility-inquiry.md) · [作品影片製作檔](video/README.md)

原始研究計畫 SHA-256 `af4611bbda686780fd5905233cea9afce0b6fe52a9436162f0687824c298cbab`。
