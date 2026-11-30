# AI Agent 執行計畫（依賴順序與停止條件）
基準 2026-11-27；本次只有初始化。後續使用者要求實作時，Agent 按以下依賴執行，實際完成逐項更新，不允許將 TODO 標完成。AI 能自主完成程式草稿、資料生成、訓練（必要時）、測試、修復及實驗報告；須留下真實人機貢獻紀錄並確認參賽資格。沒有 API 或真實使用者時交付可運作的替代與明示限制，不等待或造假。

## 工作分解
| 任務 | 內容 | 驗收／依賴 |
|---|---|---|
| T00 | 讀 AGENTS、README、原始計畫、本規格；確認 git status/branch/remote、環境 Node/Python/pnpm、機器與官方依賴文件；確認規則與模型來源 | 產生 decision log、未決策列清楚，無秘密、無外部開通 |
| T01 | 在 web/ 用官方 Next.js initializer；backend/ FastAPI 標準最小專案；直接 manifest/lock；版本固定、.env.example 寫 names | 安裝後 lint/typecheck/test/build（web）及 pytest/ruff/mypy（backend）確實執行；不留 nested git |
| T02 | Pydantic Scene/Intent/Result、OpenAPI、錯誤格式、math engine、固定模板、單元測試 | 手算案例全部通過；教師已知 scene 僅診斷 |
| T03 | Matplotlib 產圖、dev 與獨立 test family 規則、真值隔離、OCR/圖框/刻度/抽線/校準/證據、parser regression | 先用 dev；10+3 gate 過才自動主線 |
| T04 | Scene services、API、session、correction log、intent rule/LLM adapter、error handling | 真圖→scene→問答；不能靠 hardcode fixture；無 key 時標明有限模式 |
| T05 | 工作台 UI、教師核對、概述/證據、文字操作、鍵盤 focus | F01–F03/F06–F10；API schema 合同；非視覺走查 |
| T06 | ASR、可編輯 transcript、TTS/輔具輸出、停止取消/降級 | F04–F05；實際錄音與播放驗證，不預錄假即時 |
| T07 | 凍結 P0 設定、實驗 A/B/C、兩消融、評估腳本和表圖、使用者走查 | 原始資料/輸出可重跑；缺服務列 NOT_RUN；不碰 holdout 調參 |
| T08 | 最終 e2e、隱私與 secrets 檢查、修 blocking defects、同步所有 docs/README、錄影、作品說明書素材 | release-checklist.md；交付真實版本、實測數字及限制 |
| T09 | P1 訓練／折線等只在 P0 完成後且經使用者批准 | 獨立 dataset、版本和驗收；不阻塞交件 |
可並行 T02/T03（共享 schema 先定）、T05 UX/T04 API；同一介面契約改動要同步，不得多 Agent 同時改同檔。合併前跑相同測試並明示變更分類。各階段保存 task、輸入、產出、實際命令、exit status、失敗與處置。Git commit、merge、push 依 AGENTS 授權，不從「實作」推定可遠端操作。

## 執行命令（計畫，Agent 需先實作與驗證，不可聲稱已可用）
web: pnpm install --frozen-lockfile；pnpm dev；pnpm lint；pnpm typecheck；pnpm test；pnpm build；pnpm exec playwright test（先安裝必要 browser）。
backend: python3.12 -m venv .venv；.venv/bin/python -m pip install -r requirements.lock；.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000；.venv/bin/python -m pytest；.venv/bin/python -m ruff check .；.venv/bin/python -m mypy app。port 8000/3000 是計畫，可用性檢查後才固定；前端用實測 URL、精確 CORS。禁在前端存 API key。
後續實作 scripts CLI（由 Agent 建立）：python -m scripts.generate_data --seed <seed> --split dev/holdout --output <dir>；python -m scripts.freeze --config <path> --manifest <path>；python -m scripts.evaluate --condition A/B/C/B-no-third/B-no-sensitivity --run-id <id> --manifest <path>（設計成 prediction 輸出，評分程序才讀 truth）；python -m scripts.report --run-id <id>。若改命令需同步文件，並留真實 help/exit code。外部付費呼叫及部署、訓練 GPU、收集個資均不可自行授權。

## 里程碑（原計畫基準，非已完成）
11/27：T00–T03 初版與 dev gate；11/28：T04–T05 串通；11/29：T06、凍結、T07；11/30：T08、錄影與報告；12/01 23:59:59 前：完成正式報名、備份送件證據。這是壓縮排程，不能保證全部完成。12/11 初賽、12/19 決賽；截止後版本改動是否可使用須主辦確認。按實際進度採自動 P0、教師校正或數學/無障礙概念層級，絕不偷偷人工填值。

## 直接交給 Codex／Claude Code 的任務指令
「請先讀根目錄 AGENTS.md、README.md、docs/project-profile.md、docs/original-research-plan.md、docs/product-spec.md、docs/technical-design.md、docs/api-contract.md、docs/ai-models-and-training.md、docs/research-evaluation.md、docs/accessibility-ux.md、docs/implementation-roadmap.md、docs/competition.md、docs/release-checklist.md。按 T00–T08 從骨架開發至可重現原型；先 TDD 確定性 math 和資料隔離，再圖像，最後語音與評測。自主完成可安全進行的工作、遇錯診斷修正並重新驗證。不要做未核准的模型支出、外部服務、部署、Git remote/push 或 P1；缺少 API/權限／規則確認時保留文字與教師降級，實際報 NOT_RUN。所有數字、模型、資料、測試、學生/AI 貢獻如實記錄，不偽造；更新權威文件並回報實際證據。」

## 2026-11-27 實作紀錄

| 任務 | 實施與驗證 |
|---|---|
| T00 | 讀取 AGENTS、README、全部規劃與原始研究計畫。核對初始 commit `60324d6`、無 remote，以實際可用的 Node 24／Python 3.13 選擇相容版本。開發時有其他服務占用原規劃埠，改用本機 3215／8100。 |
| T01 | 官方 Next.js initializer 產生直接元件根目錄，FastAPI 按官方 ASGI 入口建立，兩邊固定依賴。啟動與品質命令見元件 README。 |
| T02 | Pydantic Scene/Intent/Result 和 OpenAPI。校準、可見域、交點、讀值、256 組交點擾動與 64 組讀值擾動、固定文字及測試。 |
| T03 | 程式繪圖與真值、證據圖、本機 Tesseract、框線與色群。開發門檻 10/10 自動通過、3/3 安全拒答。 |
| T04 | 場景與語意規則、session、圖族刪除、教師校正、可選 OpenAI。新圖經相同解析路徑。 |
| T05 | Next.js 工作台，顯示軸、系列、問題與回答，教師核對及原圖／色罩／刻度證據，OpenAPI 生成型別。 |
| T06 | whisper.cpp 及本機文字轉語音、手動確認與修正逐字稿。已有本機語音處理證據，轉寫錯誤和輔具驗收分列。 |
| T07 | 40 張封存圖、100 題，完成 B、C 診斷與兩個消融。A 正式 API 為 NOT_RUN；2026-11-30 以 Codex CLI 在 v3 封存集補跑條件 A。完整值、失敗及限制請見研究評測。 |
| T08 | 本機交付與展示驗證見 release-checklist。正式參賽由學校確認資格、補實際身分和簽名。 |
| T09 | 開發圖沒有顯示需要額外圖像訓練的瓶頸，沿用預訓練模型。 |
