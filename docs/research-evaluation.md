# 研究資料、評測與驗收規格
狀態：本機已執行資料生成、開發門檻、封存與消融評分；實測見末節。原始計畫 §12–14、§17 為研究依據。不得把任何規劃數字填成成果。

## 假設與比較
H1：對限定彩色兩直線原圖，B（OCR/VLM 候選 + CV 校準 + 數學引擎）相比 A（同一 VLM 直接看圖）可降低數值錯答且保有合理覆蓋率。H2：第三刻度及敏感度拒答降低錯尺度／近乎平行的無根據答案。H3：指定環境可非視覺完成主要查詢流程；若無 BLV 實測僅能稱工程驗收。C（人工核對 scene）診斷運算與意圖上限，不是 image-only competitor。實測狀態：2026-11-30 的條件 A 對照中，H1 在可答題未獲支持，超範圍題的差異見[末節](#2026-11-30-直接-vlm-對照條件-a)。

## 產圖與資料結構
- Matplotlib 固定 seed 程式渲染精確函數，設定兩種起始版型；改斜率截距、軸起點/正負值/小數、交點圖內外、近平行、線寬、色、字、grid、legend、圖框尺寸；先生成 scene family 再渲染。使用精確數學參數而非生成式圖像；所有資料重新以中性 UUID/ID 命名，PNG 清除 metadata。
- 計畫：20 開發圖（至少 10 合格 + 3 拒答作第一天 gate，另含其他 dev）；30 封存合成圖（每圖最多 3 個有效問題）；10 合法教材測試圖（不足如實記 N；不爬取/散布受限教材）；10 封存拒答圖；另 unit scenes。包含合理拒答近乎平行、同色、重合、缺刻度、曲線、垂直線、對數、斷軸、模糊。
- 後續路徑 backend/research/generated/{dev,holdout}/images/；manifest 公開部分只含 image_id, family_id, image_sha256, source_type, split, image_path, license_ref；真值與 eligibility/question/answer/tolerance 存 evaluator-only truth 目錄，不放前端、API、prompt 或 parser。train/val 若 P1 新增另建。
- 按 family_id（基礎幾何/來源）、版型及樣式 group split，任何同家族換色、縮放、降質只能同側；查 hash 與 family 交集為空。教材雙人核對標註或教師核對，記允許使用證據與分歧；來源不明不納入公開 repo。測試前凍結 eligibility/gold/tolerance/config/prompt；禁止看結果改分類。
- 真值 JSONL 欄位 image_id, family_id, eligible_p0, ineligibility_reason, question_id, question_text, intent_gold, series_id_gold, x_requested, gold_status, gold_x/gold_y, tolerance_x/y, annotation_source, verifier_status。圖中無可辨真值則 gold=uncertain/unsupported；teacher scene 額外資訊不可混入 B。
- 評分員讀 raw predictions + truth；模型只見 pixels/questions。測試時用隔離程序、只將圖及題目餵 app，不讓 runtime 讀取 truth。模型或 Agent 在凍結測試前不要閱讀 holdout truth；評分失敗細項可在第一次 run 保存後做錯誤分析，另用新 holdout 驗證修正版。

## 測試方法
1. Unit：手算像素正負與非零原點、第三刻度錯誤、相交（6,5）、圖外、近乎平行、同線難分、read_y x/y 界、NaN/Inf、錯系列、缺欄位、數字模板、上下文 reset；敏感度例 f=.50x+2、g=.49x+2.06，1px/40px-unit 垂移後 x 從 6 變 8.5。
2. Integration：每種支援圖從 upload 真解析到查詢；mock 服務的 failure/timeout/json invalid；ASR 負號、小數、取消；teacher 修正 audit；session isolation、delete、stale request、malicious upload；mock 只稱工程測試。
3. 第一整合日 gate：10 dev 合格中至少 8 張無人改得到正確刻度、系列及抽線，沒有讀錯刻度卻通過，3 拒答圖均無無根據數字。失敗先降級教師模式；不在 deadline 前盲目加功能。
4. A/B：同 VLM ID、同圖解析度/題目/輸出格式，A 可拒答，兩組同呼叫預算（例如同一次圖像理解＋一次回答機會）及實際最佳流程兩輪；B 解析一次後多題，A 合理 cache；記模型呼叫、token、首次圖像處理與逐題成本、重試、wall-clock；C 診斷另表。
5. 消融：B minus third-check（標示故意關閉獨立校驗），B minus sensitivity gate（不取消其他安全檢查）。同封存集合、其他條件不變；不把消融結果上線。
6. UI e2e：accessibility-ux.md A01–A08；真實非視覺測試另記環境，若無 BLV 不假稱有。

## 評分與產物
N=合格可答問題數，A=實際回答數（含正確圖內無交點這類有效分類），C=正確回答，W=A-C。coverage=A/N；answered_error=W/A（A=0 記 NA）；success=C/N；另報錯答占全部 W/N、正確拒答/out-of-scope N_out、無根據數字/N_out。拒答與服務失敗均不算回答；合法圖錯拒不算正確拒答。分 dev/holdout、synthetic/textbook/unsupported、mode、question type、family，報獨立圖數與問題數。數值 x/y 兩軸皆在各自主刻度 0.1 的容差（凍結前確認）且系列、狀態正確才算整題正確；read_y 只評 y 但系列/x 需正確。另報 MAE、標準化跨度誤差、intent accuracy、無人工圖比例、首次與逐題延遲 median/p90（小樣本標 N）、成本，拒答率。比較以分子分母/同題配對表及差異圖呈現，不聲稱統計顯著或普遍成效。C 診斷與 teacher result 不加回 B。
原始預測 JSONL：run_id、condition、image_id、question_id、result status、raw/display values、reason_codes、scene_hash、model/config/prompt、elapsed_ms、calls/tokens、error（無 PII）。輸出 runs/<run_id>/{manifest.json,predictions.jsonl,scores.csv,summary.json,errors.csv,report.md,figures/}。記原始 run、不可覆蓋；重跑新 ID，清楚說明為何。
工程品質目標（不是官方配分或實測）：第一門檻如上；封存合成可答題 success 目標 >=80%、coverage >=85%、answered_error <=10%，超範圍無根據數值目標 0；教材另報不硬設漂亮數字；所有數學 unit、主要 e2e、A01–A08 無阻斷。未達不刪錯題或改標準，誠實定位有限原型。

## 本次封存結果

在 macOS 26.4 Apple Silicon、Python 3.13.3、Tesseract 5.5.2/eng 上執行。程式配合固定 seed `20261127` 繪製兩個版型的線性圖和超範圍圖。開發集 20 圖、50 題，其中 15 圖、45 題可答。首批 10 張合格圖的刻度與三項答題均通過，緊接的 3 張超範圍圖均無座標輸出。完整開發集 45/45 題正確，5/5 題正確拒答。

封存 run `holdout-20261127-v1` 在結果產生前保存來源、資料、設定與 OCR 權重雜湊，檢查 dev 與 holdout 的 family ID、PNG hash 不交疊。共 40 張程式繪製圖，30 張可答圖各三題、10 張超範圍圖各一題。評分容差為各軸主刻度 × 0.1；查值還核對同一條線及 x。

| 條件 | 正確／可答 | 覆蓋率 | 錯答／已回答 | 正確拒答／範圍外 | 範圍外無根據數字 |
|---|---:|---:|---:|---:|---:|
| A 直接 OpenAI API | NOT_RUN | — | — | — | — |
| B 本機完整管線 | 90/90 | 90/90 | 0/90 | 10/10 | 0 |
| C 已知幾何診斷 | 90/90 | 90/90 | 0/90 | 不適用 | 不適用 |
| 拿掉第三刻度校驗 | 90/90 | 90/90 | 0/90 | 8/10 | 2 |
| 拿掉敏感度校驗 | 90/90 | 90/90 | 0/90 | 9/10 | 1 |

B 的 90 個正確答案包括 87 個數值答覆與 3 個圖內無交點。30 個合格圖均建立正確刻度，y 的平均絕對誤差為 0.0081 軸單位，Y 軸跨度標準化平均誤差 0.00077。B 推論以四組工作執行，解析中位數 1.13 秒、p90 1.49 秒（N=40），單題中位數 0.20 ms、p90 0.46 ms（N=100）。這是本機批次資料，瀏覽器實際上傳、語音和聲音播放另行驗證。

拿掉第三刻度校驗後，錯誤中間刻度 `holdout-031` 與跳刻度 `holdout-038` 被錯誤放行。移除敏感度後，近平行 `holdout-032` 回傳不穩定交點。C 由評分端從繪圖參數建立已知幾何，定位數值引擎的上限。它不代表人工核對過的實際教材，亦未加計到 B。

實際教材範圍檢查另用 University of Waterloo CEMC 的 [Lesson 1 圖 XT1a](https://courseware.cemc.uwaterloo.ca/42/assignments/1133/4)，CC BY-NC-SA 4.0，414 × 406。原圖含方程式標籤且缺完整矩形圖框，程式回 `UNSUPPORTED_GRAPH`，問答無座標。此圖僅在本機檢查，排除於正式分母與所有外部模型輸入。OpenStax 候選含虛線，亦有 [LLM 使用限制](https://openstax.org/books/algebra-1/pages/2-2-3-graphs-of-systems-of-equations)，未納入評測。目前合格教材集 N=0。2026-11-30 另以 Wikimedia Commons 開放授權圖補做第三方檢查，見[末節](#2026-11-30-十字座標軸與第三方開放授權圖)。

## 重建與查證

從 `backend/` 執行，先完成 [依賴安裝](../backend/README.md)。命令會寫入被忽略的工作目錄。原始執行有固定版本與來源雜湊，重跑使用新 run ID。

```bash
.venv/bin/python -m scripts.generate_data --seed 20261127 --split dev --output research/generated/dev-release
.venv/bin/python -m scripts.generate_data --seed 20261127 --split holdout --output research/generated/holdout-release
.venv/bin/python -m scripts.freeze --seed 20261127 --manifest research/generated/holdout-release --dev research/generated/dev-release --config research/runs/reproduction-freeze.json
.venv/bin/python -m scripts.evaluate --manifest research/generated/holdout-release --freeze research/runs/reproduction-freeze.json --run-id reproduction
.venv/bin/python -m scripts.report --run-id reproduction
```

`scripts.predict` 子程序的輸入只有圖像 ID、路徑、來源分類和題目。評分才開啟 evaluator-only truth，C 診斷也由評分端建立。封存的結果與可讀證據見 [研究封存目錄](../backend/research/evidence/)。

### Codex CLI 小樣本交叉檢查

另在開啟網路的現有 ChatGPT 登入中，使用 Codex CLI 0.172.0、`gpt-6.2-sol`、`medium`，在一個模型回合提供 5 張自製封存圖及各一題。無評分真值、其他資料讀取或工具操作。模型答對 3/3 題可答問題，範圍外正確拒答 1/2。近平行圖給出座標。本機 B 在相同 5 題中答對 3/3、拒答 2/2。題號、輸出、token 用量及逐題配對見 [Codex CLI 紀錄](../backend/research/evidence/holdout-20261127-v1/codex-cli/summary.json)。這是一次多圖探索性檢查，單次請求條件及樣本規模與正式 A/B 設計不同。

## 2026-11-28 競賽優化評測

### 第一版回歸

固定 seed 重新渲染 40 張 v1 圖表，三份資料雜湊與舊封存相同。納入多圖框修正與新增數學查詢後，完整回歸仍為 90/90 題正確、10/10 題安全拒答、無超範圍數字。原有封存仍可獨立查證。 [新版回歸](../backend/research/evidence/v1-replay-20261128-p1/summary.json)

### 多樣式圖表封存 v2

用 seed `20261128` 產生 28 張開發圖和 52 張封存圖。包含矩形與 L 型開放軸、內向／外向／雙向刻度、四色配對、字型與字級變化、內外圖例、不同尺寸及 JPEG。每張合格圖三題，含穩定圖內無交點題。每張超範圍圖一題。版型、配色、尺寸與其他變化有組合關係，這是泛化壓力測試。正式評測前檢查 family 與圖像雜湊，開發集與封存集交集均為零。一次早期凍結在推論前發現重複圖像並阻擋。後續一輪凍結清單的 seed 填寫有誤，已用正確 seed 對同一批圖重新凍結及執行，核對計數一致。 [正式封存](../backend/research/evidence/holdout-20261128-v2-release/report.md)

| 條件 | 答對／可答 | 錯答／已回答 | 安全拒答／超範圍 | 超範圍座標 |
|---|---:|---:|---:|---:|
| B 本機完整管線 | 66/120 | 0/66 | 11/12 | 1 |
| C 已知幾何診斷 | 120/120 | 0/120 | — | — |
| 拿掉第三刻度驗證 | 85/120 | 2/87 | 9/12 | 3 |
| 拿掉敏感度驗證 | 66/120 | 0/66 | 10/12 | 2 |

B 的 22/40 張合格圖建立正確刻度，在已答的數值題中 y 平均絕對誤差 0.01023 軸單位。覆蓋不足主要與線條中斷或擬合疑義、刻度 OCR 無法確立線性有關。錯誤放行的 `v2-holdout-051` 有外層 L 軸及內層矩形，舊路徑只選到內層。修正後同時尋找兩類候選，若偵測到明顯不同的主圖框則要求核對。圖框修正以新案例和 v1 回歸驗證。放寬獨立刻度門檻雖提高覆蓋，額外帶來錯答與超範圍座標。

```bash
.venv/bin/python -m scripts.generate_data_v2 --seed 20261128 --split dev \
  --output research/generated/dev-v2-reproduction
.venv/bin/python -m scripts.generate_data_v2 --seed 20261128 --split holdout \
  --output research/generated/holdout-v2-reproduction
.venv/bin/python -m scripts.freeze --seed 20261128 \
  --manifest research/generated/holdout-v2-reproduction --dev research/generated/dev-v2-reproduction \
  --config research/runs/holdout-v2-reproduction-freeze.json
.venv/bin/python -m scripts.evaluate --manifest research/generated/holdout-v2-reproduction \
  --freeze research/runs/holdout-v2-reproduction-freeze.json --run-id holdout-v2-reproduction
```

用目前程式重跑 v2 會使用修正後的程式碼。上述表格對應修正前的獨立凍結 run，保留失敗記錄和當時程式雜湊。

### 多圖框修正後的 v3 補驗

修正同時檢查兩種主圖框後，先驗證三種專門重建的多主框配置，涵蓋外層 L 含內層矩形、外層矩形含內層 L 和並排。再用 seed `20261129`、`--suite v3` 生成新 52 張圖。確認其圖像及幾何 family 和 v2 開發集及封存集均無交集，凍結後才推論。B 回答 80/120 題且全部正確，12/12 超範圍題安全拒答，無範圍外座標。27/40 張合格圖建立正確刻度，y 平均絕對誤差 0.01224 軸單位，四工作程序解析中位數約 1.75 秒、p90 約 2.96 秒。v2 和 v3 樣本不同，兩份成績應分別解讀。單一偵測瓶頸不足以支撐額外訓練，目前沿用原模型權重。 [v3 補驗](../backend/research/evidence/holdout-20261128-v3-safety/report.md)

加入 P1 課堂查詢後，以同一份 v3 資料重跑，答對、拒答、超範圍座標及正確軸刻度計數與封存結果一致。 [P1 回歸](../backend/research/evidence/v3-replay-20261128-p1/summary.json)

```bash
.venv/bin/python -m scripts.generate_data_v2 --suite v3 --seed 20261129 --split holdout \
  --output research/generated/holdout-v3-reproduction
.venv/bin/python -m scripts.freeze --seed 20261129 \
  --manifest research/generated/holdout-v3-reproduction --dev research/generated/dev-v2-reproduction \
  --config research/runs/holdout-v3-reproduction-freeze.json
.venv/bin/python -m scripts.evaluate --manifest research/generated/holdout-v3-reproduction \
  --freeze research/runs/holdout-v3-reproduction-freeze.json --run-id holdout-v3-reproduction --condition B
```

### 逐字稿提示詞

同一份 20 句 Meijia 合成錄音配對執行 40 次本機 Whisper base，兩個條件各以 62 項預先宣告的數字、負號、軸、線名、交點或追問檢查評分。無提示的錯誤為 20/62（32.26%），繁中數學提示為 4/62（6.45%），逐句完全通過由 7/20 提升至 17/20。仍有「負三」變成「負30」等錯誤。應用預設啟用提示，語音逐字稿保留原文並需確認。真人語音和盲／低視能可用性尚待驗證。 [最終配對證據](../backend/research/evidence/asr-20261128-math-context-v3/report.md)

```bash
.venv/bin/python -m scripts.evaluate_asr --output research/runs/asr-reproduction
```

### 獨立繪圖引擎

8 張圖使用 macOS Swift／CoreGraphics 渲染，獨立於 Matplotlib。圖樣與數學真值均由專案生成，用於檢查替代繪圖引擎與不同像素排版。B 在 24 題中答對 17 題，已回答 17 題均正確，6/8 張圖取得正確軸刻度，y 平均絕對誤差 0.00368 軸單位。已知幾何的 C 診斷為 24/24。合格教材集仍為 N=0。 [獨立引擎報告](../backend/research/evidence/coregraphics-20261128-v2-release/report.md)

```bash
.venv/bin/python -m scripts.generate_independent_fixtures --seed 20261128 \
  --output research/generated/independent-reproduction
.venv/bin/python -m scripts.freeze --seed 20261128 \
  --manifest research/generated/independent-reproduction \
  --config research/runs/independent-reproduction-freeze.json
.venv/bin/python -m scripts.evaluate --manifest research/generated/independent-reproduction \
  --freeze research/runs/independent-reproduction-freeze.json --run-id independent-reproduction
```

### 雲端對照乾跑

A 為每題直接 VLM 作答，B 為本機 OCR、CV 與確定性數學，`B+VLM` 為每張圖補一次模型候選證據。候選與本機對應位置可以核對，B 與 `B+VLM` 使用相同本機接受門檻。配對比較按同一張圖及題號。API 版的 A、`B+VLM` 因無額度授權維持 `NOT_RUN`。2026-11-30 改以 Codex CLI 完成 v3 封存集的條件 A，見下節。

使用上方 `reproduction-freeze.json` 及資料可試算；`--limit` 對所有條件選取同一組分散於清單各處的影像。乾跑不初始化模型提供者，且不產生預測。實際乾跑選 8 張圖、20 題。A 20 次及 `B+VLM` 8 次請求，計入一次瞬時重試後最多 56 次嘗試。以每次 8,192 個輸入估計 token 及 2,400 個輸出 token 上限試算為約 USD 2.26。請求數有執行上限，輸入 token 及費用由模型計價與實際用量決定。 [實際乾跑](../backend/research/evidence/openai-preview-20261128/summary.json) · [官方模型費率](https://developers.openai.com/api/docs/models/gpt-6.2-sol)

```bash
.venv/bin/python -m scripts.evaluate --manifest research/generated/holdout-release \
  --freeze research/runs/reproduction-freeze.json --run-id openai-dry-run \
  --condition A --condition B+VLM --condition B --limit 8 --dry-run
```

獲得費用與資料授權後可使用新的 `--run-id`，改用 `--allow-cloud --max-estimated-cost <核准美元試算上限>`，並以環境變數設定正式 OpenAI Key、模型 `gpt-6.2-sol`、共同推理 effort 和涵蓋重試的 `GRAPHVOICE_REQUEST_BUDGET`。429、暫時伺服器或連線錯誤最多重試一次。報告保存請求嘗試、回傳 token 及試算，外部服務帳務仍須由擁有者確認。

## 2026-11-30 直接 VLM 對照（條件 A）

使用既有凍結的 v3 封存集（seed `20261129`，52 張圖、132 題）。重建資料的 `manifest.json`、`questions.jsonl`、`truth.jsonl` 與 `prompts/baseline.txt` 雜湊都與 v3 凍結清單相同。A 經 Codex CLI 0.172.0 以 `gpt-6.2-sol`、effort `high` 執行，每張圖一次呼叫並回答該圖全部題目。執行時不載入使用者設定、沙箱唯讀，工作目錄只放該張圖。真值只在全部預測寫入後由評分端讀取，評分沿用 `scripts/evaluate.py`。52 次呼叫全部成功，模型未執行任何工具。透過 ChatGPT 訂閱執行，沒有使用 API key，美元成本未量測。

| 條件 | 答對／可答 | 錯答／已回答 | 安全拒答／超範圍 | 超範圍仍給座標 | y 平均絕對誤差 | 延遲 |
|---|---:|---:|---:|---:|---:|---|
| A 直接 VLM（Codex CLI） | 120/120 | 0/120 | 8/12 | 4 | 0.00684 | 每題中位數約 6.0 秒，需網路 |
| B 本機完整管線（v3 封存原結果） | 80/120 | 0/80 | 12/12 | 0 | 0.01224 | 每圖解析中位數約 1.75 秒，離線 |

同題配對：可答 120 題中，兩者都答對 80 題，只有 A 答對 40 題，只有 B 答對 0 題。超範圍 12 題中，兩者都拒答 8 題；近平行、同色、低清晰度、線段遮擋 4 題 A 給出座標，B 拒答。同色圖依凍結範圍屬拒答，因兩線身分無法區分，A 給出的交點本身未必錯。

**H1 在可答題上沒有得到支持**：兩者錯答都是 0，A 的覆蓋率更高。可以主張的是 H2 方向的差異：不該作答時，A 有 4/12 仍給數字，B 為 0/12；B 的答案附刻度、擬合線及敏感度證據並可由教師核對，可離線且無外部費用。這是單一模型、單次執行、程式合成圖的結果，超範圍樣本只有 12 題，不作統計顯著或普遍性主張。 [對照報告](../backend/research/evidence/codex-a-20261130-v3/report.md) · [逐題配對](../backend/research/evidence/codex-a-20261130-v3/paired-A-vs-B.csv)

```bash
.venv/bin/python -m scripts.generate_data_v2 --suite v3 --seed 20261129 --split holdout \
  --output research/generated/holdout-v3-codexA
.venv/bin/python -m scripts.codex_baseline --manifest research/generated/holdout-v3-codexA \
  --frozen-manifest research/evidence/holdout-20261128-v3-safety/manifest.json \
  --output research/runs/holdout-v3-codexA-<日期> --workers 4
```

## 2026-11-30 覆蓋率改進與 v4 封存

只用開發集診斷：v2 dev（seed `20261128`）、v3 dev（`20261129`）及新增 v3 dev（`20261130`）各 28 張圖。修改前 B 答對 87/144 可答題，最大宗失敗是框內圖例遮住彩線造成的 `DISCONTINUOUS_SERIES`（13/48 張合格圖）。另試過刻度 OCR 多重放大與二值化重讀，開發集結果完全相同，已移除。

採用的修正：只有在兩個不同色圖例標記與文字都辨識成功，且找得到包住它們的小型封閉邊框時，才接受該框範圍內的線段缺口，並把線切成多段可見區間；擬合仍只用實際看得到的像素。查詢落在遮擋處回 `out_of_domain`，交點原解或擾動解可能落在缺口時回 `uncertain`。第三刻度、校準殘差、直線殘差、可見域與交點敏感度門檻都沒有放寬。解析版本 2.1.0。開發集結果升到 117/144，錯答與超範圍座標維持 0；刻度 OCR 失敗（8/48）沒有改善。工作台的線條說明與朗讀改為列出全部可見區段，並說明中間被遮住的部分不可查。

改完後才重跑舊封存，並以全新 seed `20261201`、`--suite v4` 產生 52 張圖。v4 的圖像雜湊、幾何 family 及跨版型線組與所有既有 dev／holdout／CoreGraphics 圖均無交集，凍結後才推論。

| 圖集 | 答對／可答 | 錯答／已回答 | 安全拒答／超範圍 | 超範圍座標 | 正確刻度／合格圖 | y 平均絕對誤差 |
|---|---:|---:|---:|---:|---:|---:|
| v1 回歸 | 90/90 | 0/90 | 10/10 | 0 | 30/30 | 0.00805 |
| v3 回歸（原封存 80/120） | 92/120 | 0/92 | 12/12 | 0 | 31/40 | 0.01232 |
| **v4 獨立封存** | **70/120** | **0/70** | **12/12** | **0** | **24/40** | **0.01048** |

v3 回歸多答對 12 題，原本答對的題目全部維持正確。v4 是新樣本，成功率 58.3%，低於工程目標（success ≥ 80%、coverage ≥ 85%）；v3 與 v4 樣本不同，不能把兩者差異當成改進幅度。v4 沒有舊版程式的同圖對照。資料與證據目錄名稱中的 `20261201` 是 v4 的 seed，實際執行日為 2026-11-30。 [v4 封存](../backend/research/evidence/holdout-20261201-v4/report.md) · [v1 回歸](../backend/research/evidence/v1-replay-20261201-coverage/summary.json) · [v3 回歸](../backend/research/evidence/v3-replay-20261201-coverage/summary.json)

```bash
.venv/bin/python -m scripts.generate_data_v2 --suite v2 --seed 20261128 --split dev --output research/generated/dev-v2
.venv/bin/python -m scripts.generate_data_v2 --suite v4 --seed 20261201 --split holdout --output research/generated/holdout-v4
.venv/bin/python -m scripts.freeze --seed 20261201 --manifest research/generated/holdout-v4 \
  --dev research/generated/dev-v2 --config research/runs/v4-freeze.json
.venv/bin/python -m scripts.evaluate --manifest research/generated/holdout-v4 \
  --freeze research/runs/v4-freeze.json --run-id holdout-v4-reproduction --condition B
```

`scripts.freeze` 的 `--dev` 只檢查一個開發集；v4 對其他所有資料集的擴充隔離是執行當下另外比對的，比對方法見 [v4 報告](../backend/research/evidence/holdout-20261201-v4/report.md)。

## 2026-11-30 十字座標軸與第三方開放授權圖

### 第三方開放授權圖（基準）

19 張圖取自 Wikimedia Commons，授權為公有領域、CC0、CC BY 或 CC BY-SA。其中 3 張出自義大利開放高中教科書 *Matematica C3*（Dimitrios Vrettos，CC BY 3.0），原始 TikZ 檔有精確方程式，可作正確答案來源。資格、題目與答案在執行前寫入 [spec.json](../backend/research/open-materials/spec.json)；圖像以 900 px 寬下載、透明背景疊白底，授權、作者頁與雜湊記在 [sources.lock.json](../backend/research/open-materials/sources.lock.json)。圖像不放進 repository。台灣教育雲有 CC BY-NC 授權的直線與聯立方程式教材，但下載需登入，本次未取得。

第一次執行時，符合 P0 內容的兩張教科書圖（fig005 交點 A(2;4)、fig006 兩平行線）共 6 題全部轉核對，原因是十字座標軸不支援；16 張超範圍圖 16/16 安全拒答，0 個無根據數字。 [基準報告](../backend/research/evidence/open-materials-20261130-baseline/report.md)

### 十字軸支援

依上述缺口新增十字軸版型，只用新產生的 `--suite v5` 合成開發集（seed `20261202`、`20261203`）調整，開發過程不讀取開放教材與任何封存集。兩軸須在資料區內近乎垂直交叉並向兩側延伸，每軸至少三個線性刻度並通過第三刻度檢查，正負刻度推得的原點須與交叉處吻合；與矩形或 L 軸同時成立、或有多組十字軸時要求核對。解析版本 2.2.0。開發集 15/96 → 48/96（十字軸 0/78 → 33/78），錯答與超範圍座標維持 0。

| 圖集 | 答對／可答 | 錯答／已回答 | 安全拒答／超範圍 | 超範圍座標 |
|---|---:|---:|---:|---:|
| **v5 全新封存（seed `20261204`）** | **68/120** | **0/68** | **12/12** | **0** |
| └ 十字軸／L 軸／矩形 | 50/96、12/12、6/12 | — | — | — |
| v1 回歸 | 90/90 | 0/90 | 10/10 | 0 |
| v3 回歸 | 92/120 | 0/92 | 12/12 | 0 |
| v4 回歸 | 70/120 | 0/70 | 12/12 | 0 |

v1、v3、v4 共 364 題的狀態與正誤逐題和修改前一致。v5 凍結前以 `scripts.freeze --compare` 對 12 個既有資料集核對 family 與圖像雜湊，交集皆為 0。 [v5 封存](../backend/research/evidence/holdout-20261204-v5/report.md) · [v1](../backend/research/evidence/v1-replay-20261204-cross/summary.json) · [v3](../backend/research/evidence/v3-replay-20261204-cross/summary.json) · [v4](../backend/research/evidence/v4-replay-20261204-cross/summary.json)

### 實作完成後的開放教材獨立檢查

同一份 spec 與相同雜湊的圖重新執行，沒有據此修改程式。fig005 仍為 `UNSUPPORTED_GRAPH`；fig006 已辨識為十字軸，但 x／y 刻度讀不出且線條身分不明確，仍轉核對；超範圍 16/16 安全拒答。**合成十字軸的進步沒有轉移到這兩張 LaTeX／TikZ 教科書圖**（Computer Modern 字型、負號字元、虛線格線、線端標籤）。真實教材上安全性維持，但自動作答仍為 0/6。 [獨立檢查](../backend/research/evidence/open-materials-20261130-cross/report.md)

```bash
.venv/bin/python -m scripts.evaluate_open_materials fetch --output research/generated/open-materials
.venv/bin/python -m scripts.evaluate_open_materials evaluate --images research/generated/open-materials \
  --output research/runs/open-materials-<日期>
.venv/bin/python -m scripts.generate_data_v2 --suite v5 --seed 20261204 --split holdout \
  --output research/generated/holdout-v5
```

## 決賽版實測

2026-12-13，macOS 26.4、Python 3.13.3、Tesseract 5.5.2。以下由 Codex 執行，使用 B 本機自動管線。雲端候選與意圖關閉，沒有重跑模型 A。H1 仍以先前 v3 的同圖對照判讀。

### 同一批新圖，兩個版本

保留 v5 產生器，另取 seed `20261213`。40 張範圍內圖每張 3 題、12 張範圍外圖各 1 題，共 52 張、132 題。新舊版每次推論前分別凍結。兩份清單的圖、題目、真值與門檻雜湊一致。核對 6 批既有開發集和 v1–v5 封存的圖像 SHA-256 與幾何 family，均無交集。兩次清單都記錄工作區有差異，已逐一比對舊版來源與 `906a6fa`、新版來源與本機實作，符合各自清單。推論端不讀真值。

| 條件與逐題證據 | 範圍內答對 | 已答中錯答 | 未答 | 範圍外安全拒答 | 放行錯軸 |
|---|---:|---:|---:|---:|---:|
| [修改前](../backend/research/evidence/finals-20261213-before/B-scores.csv) | 57/120 | 0/57 | 63 | 12/12 | 0/19 |
| [決賽版](../backend/research/evidence/finals-20261213-after/B-scores.csv) | 57/120 | 0/57 | 63 | 12/12 | 0/20 |

按 question_id 配對，53 題兩版皆正確、59 題皆未答、4 題由未答變正確、4 題由正確變未答。新版在這批新圖**沒有增加總答對數**，成功率 47.5%，低於自訂的 80% 目標。只能說這批沒有觀察到錯答。共用一張圖的三題不獨立，勿把 120 題當成 120 張不同圖片。兩輪受本機負載影響，不作速度提升主張。詳見[舊版清單](../backend/research/evidence/finals-20261213-before/manifest.json)、[新版清單](../backend/research/evidence/finals-20261213-after/manifest.json)和[新版摘要](../backend/research/evidence/finals-20261213-after/summary.json)。

之後以 v5 的 6 組開發圖（seed 尾碼 02、03、06、07、08、09，皆為 202612）只做診斷。每組取 16 張合格圖，96 張中 37 張出現品質原因，其中 19 張有 y 刻度難讀、13 張有 x 刻度難讀，標記可重疊。圖線遮字可能讓原字只剩局部。未據此調整封存版本或補猜缺字。

複評後只修正 `app/intent.py` 的澄清提示文字，該檔目前雜湊與上述清單不同。以封存的 scene、對應 questions.jsonl 重播 `understand` 與 `answer`，決賽版新圖 132 題和下列五批回歸 628 題共 760 題，意圖種類、系列、x、是否需澄清、結果狀態及 values 全數相同。94 筆內部 clarification_question 有差異，但這些場景都在品質檢查時攔下，760 筆最終 display_text 也相同。這次沒有重新 OCR 或改寫封存。可回答場景上的提示差異另外用[瀏覽器案例](../web/e2e/finals.spec.ts)檢查。

### 舊圖回歸

重建後核對每批原始 manifest 雜湊相符。這些圖已見過，適用於檢查回歸。v2 參照當年的 release，未把它當成 12 月 13 日剛測的舊版。每列連結目錄另附凍結清單、逐題 CSV 與 gzip 壓縮預測。

| 資料 | 前次記錄 | 本次答對 | 已答中錯答 | 範圍外安全拒答 |
|---|---:|---:|---:|---:|
| [v1](../backend/research/evidence/replay-20261213-v1/summary.json) | 90/90 | 90/90 | 0/90 | 10/10 |
| [v2](../backend/research/evidence/replay-20261213-v2/summary.json) | 66/120 | 98/120 | 0/98 | 12/12 |
| [v3](../backend/research/evidence/replay-20261213-v3/summary.json) | 92/120 | 103/120 | 0/103 | 12/12 |
| [v4](../backend/research/evidence/replay-20261213-v4/summary.json) | 70/120 | 93/120 | 0/93 | 12/12 |
| [v5](../backend/research/evidence/replay-20261213-v5/summary.json) | 68/120 | 74/120 | 0/74 | 12/12 |

### 實際教材與教師模擬

按 [來源鎖定檔](../backend/research/open-materials/sources.lock.json)既有圖檔網址取圖並依原規格疊白底，19 張中 18 張符合輸入雜湊。`open-010` 的新圖不符，排除且未覆寫鎖定。18 張中 1 張原訂不計分，其餘 17 張的超範圍 15 題全拒答，2 張範圍內教材的 **6 題自動回答 0 題**。fig005 無法確認圖框，fig006 的兩軸刻度及線條分離未通過。[自動結果及排除理由](../backend/research/evidence/open-materials-20261213/summary.json)

另由 Codex 依原圖讀取圖框、每軸三個刻度及兩條線端點，透過校正 API 建立 `teacher_prepared` 場景，再用 Chrome 逐欄重播。以原題、原容差 0.1 核對兩次結果。下列 6 題是同一批題目，不能加進自動分子，也沒有真人參與。

| Matematica C3 圖片與標定紀錄 | 交點 | 兩道讀值 | 核對 |
|---|---|---|---|
| [fig005](https://commons.wikimedia.org/wiki/File:Algebra1_stm_fig005_car.svg) · [輸入與結果](../backend/research/evidence/open-materials-20261213/teacher-simulation-1.json) | 約 (2.003, 3.997) | 紅線 x=1.5 時約 4.499，藍線 x=3 時約 −0.004 | 3/3 |
| [fig006](https://commons.wikimedia.org/wiki/File:Algebra1_stm_fig006_car.svg) · [輸入與結果](../backend/research/evidence/open-materials-20261213/teacher-simulation-2.json) | 共同可見範圍無交點 | 紅線 x=0 時約 −2.332，藍線 x=3 時約 1.001 | 3/3 |

兩圖原作者為 Dimitrios Vrettos，依 [CC BY 3.0](https://creativecommons.org/licenses/by/3.0/) 取用。測試使用 Wikimedia Commons 轉成 PNG 後疊白底的版本。此處只保存標定值與測試記錄，沒有重新散布教材圖檔。

### 重現方式

在 `backend/` 使用新輸出目錄。以下是重建新圖與新版 B 的最短指令。完整隔離核對另依清單使用 `--dev` 與多個 `--compare`。回歸則沿用對應版型和 seed（v1–v5 依序為 20261127、20261128、20261129、20261201、20261204）。

```bash
D=$(mktemp -d)
.venv/bin/python -m scripts.generate_data_v2 --suite v5 --seed 20261213 --split holdout --output "$D/images"
.venv/bin/python -m scripts.freeze --seed 20261213 --manifest "$D/images" --config "$D/freeze.json"
.venv/bin/python -m scripts.evaluate --manifest "$D/images" --freeze "$D/freeze.json" --runs "$D/runs" --run-id reproduction --condition B
```

若已備妥原圖，執行 `.venv/bin/python -m scripts.evaluate_open_materials evaluate --images "$IMAGE_DIR" --output "$D/open" --matched-only`。省略 `--matched-only` 時遇到雜湊不符即中止。啟動前後端後，在 `web/` 執行 `node e2e/verify-practice.mjs "$IMAGE_DIR"`，程式先核對兩張圖的雜湊再填表。練習頁的獨立測試見[操作紀錄](operation-test-log.md#決賽版操作實測)。

## 教材版實測

2026-12-13。以下全部使用條件 B，本機 CPU、Tesseract 5.5.2、Python 3.13.3，無外部推論或教師提示。以教材頁面中的圖為輸入，不含拍攝整頁、歪斜、手寫或台灣教材。主張限於下列樣本。自動、教師模擬、縮放和語音結果分開，不重複加總。

| 材料與用途 | 分母與結果 | 可核對紀錄 |
|---|---|---|
| Matematica C3 fig005、fig006，曾用於開發 | 2.3.0 自動 0/6 → 2.5.0 自動 6/6，兩圖各含交點判斷及兩題讀值。另 15/15 超範圍題拒答。19 張鎖定圖排除雜湊不符的 open-010，另 1 張原規格不計分 | [先前](../backend/research/evidence/open-materials-20261213/summary.json) · [本次](../backend/research/evidence/books-20261213/open/summary.json) |
| OpenStax 第一批五張，2.4.0 首次隔離測試 | 交點判斷 0/5，兩線讀值配對 0/5。五張均轉核對 | [首測](../backend/research/evidence/books-20261213/initial/summary.json) |
| 同五張，已看結果後開發 2.5.0 再測 | 交點判斷 4/5，配對 4/5。第 1 張 B 線讀值與第 2 張交點不穩定。其餘三張兩項均通過 | [開發回放](../backend/research/evidence/books-20261213/replay/summary.json) |
| **另取 OpenStax 三張習題，2.5.0 首次隔離測試** | **交點判斷 1/3，配對 1/3**。第 9、11 題刻度未通過，第 9 題另有線段中斷。第 39 題正確判定可見範圍內無交點，兩線讀值約 −1.319 和 −0.986。沒有在這批新圖答出數值交點 | [新圖結果](../backend/research/evidence/books-20261213/transfer/summary.json) · [凍結](../backend/research/evidence/books-20261213/transfer/freeze.json) |
| 先前 v5 版型 20261213 的 52 張合成圖 | 同 132 題逐題比對狀態、正誤與數值誤差，差異 0。答對 57/120、錯答 0、未答 63。超範圍安全拒答 12/12。仍低於原定成功率 80% | [2.5.0 回歸](../backend/research/evidence/books-20261213/synthetic/summary.json) |
| Matematica C3 同圖變體，僅工程壓力測試 | LANCZOS 縮至 90% 答對 0/6，放大到 110% 答對 6/6，原尺寸 JPEG 品質 95 答對 3/6。合計 9/18、其餘拒答 | [逐題](../backend/research/evidence/books-20261213/open/stress.json) |

兩批 OpenStax 來自同一本 Elementary Algebra 1e，經 LibreTexts 取用，頁面標示 CC BY 4.0。詳見[例題篩選與出處](../backend/research/books-independent/README.md)與[習題篩選與出處](../backend/research/books-transfer/README.md)。另以未入選的例 22 重合線及習題 31、41 觀察版面，故僅能稱同書不同題目測試。例 22 辨認兩軸刻度仍因無法分離線條而拒答。習題 31 的密集數字重疊灰格仍難辨識。不得把同版面或同書結果視為跨教材驗證。Codex 標註並代回原式複算，未經第二人或教師核對。

兩批各自鎖定所有 PNG、題目、規格、程式與設定。每批先寫出全部預測，再開規格核對。兩次查值沒有圖例可指定哪條為 A，故要求同場景兩個不同線號、同一個指定 x，兩個 y 排序後都在 0.1 容差內才算一組通過。拒答照計分母。交點兩軸各容許 0.1，無交點須明確判定且不報數字。歷史 2.4.0 只留雜湊、預測與計分，工作區目前為 2.5.0。直接看圖模型未重跑，不能由此宣稱優於 VLM。

### 重跑教材版

在 `backend/` 執行，首次下載後可以離線測。下載器拒絕覆寫，若已有同批圖片則跳過取圖兩行。分批預測指令只傳圖檔和問題給推論程式。評分程式也可直接讀取證據目錄裡的壓縮預測。

```bash
export PYTHONPATH=.
D=$(mktemp -d)
for batch in books-independent books-transfer; do
  .venv/bin/python "research/$batch/fetch.py"
  .venv/bin/python "research/$batch/run.py" "research/generated/$batch" "$D/$batch"
  .venv/bin/python research/score_books.py "$D/$batch" "research/$batch/spec.json"
done
.venv/bin/python -m scripts.evaluate_open_materials demo --output research/generated/textbook-demo
.venv/bin/python research/books-independent/robustness.py research/generated/textbook-demo
```

Matematica C3 的出處與歷史教師取點見[實際教材與教師模擬](#實際教材與教師模擬)。兩張展示圖的遠端縮圖檔案位元已有變更，依既有疊白底程序產出的輸入 PNG 則與原始鎖定完全相同。

### 2.5.1 複評後回歸

2.5.0 經只讀模擬評分後，修正低解析度長刻度、窄數字被彩線截斷、JPEG 圓點暈邊及分數問句提示。以下都是同圖重測。原始分母及拒答均保留，不能當作另一批獨立教材。

| 測項 | 2.5.1 實測 |
|---|---|
| [原教材](../backend/research/evidence/books-20261213/patch/open/summary.json) | 自動 6/6、超範圍安全拒答 15/15，維持排除 open-010 |
| [原變體](../backend/research/evidence/books-20261213/patch/open/stress.json) | 原本 9/18，修補後 18/18。90%、110%、JPEG 95 三種各 6/6。這些變體用於調整程式 |
| [追加變體](../backend/research/evidence/books-20261213/patch/open/additional.json) | [固定程式](../backend/research/evidence/books-20261213/patch/open/additional.sha256)後另測 80%、95%、105%、120%、JPEG 85、JPEG 90，依序答對 3、6、3、0、0、3 題，每組 6 題。合計 15/36，另 21 題拒答。沒有不同書頁或手機實拍 |
| [五張例題](../backend/research/evidence/books-20261213/patch/replay/summary.json)與[三張習題](../backend/research/evidence/books-20261213/patch/transfer/summary.json) | 與 2.5.0 每題預測值、狀態、原因完全相同。例題交點及配對各 4/5，習題各 1/3 |
| [合成回歸](../backend/research/evidence/books-20261213/patch/synthetic/summary.json) | 57/120 答對、0 錯答，12/12 安全拒答。132 題的正誤、狀態及誤差欄位與 2.5.0 相同 |

重跑追加條件使用 `PYTHONPATH=. .venv/bin/python research/books-independent/robustness.py research/generated/textbook-demo --additional`。原變體與追加變體都從兩張原始鎖定輸入直接轉換，每張三題。每組的三題共用同一次解析，不能當成三張獨立圖片。

## 教材與新圖複驗

2026-12-13，本機 Codex 執行。只測 B 自動管線，未重跑 VLM 對照、真人測試或付費服務。實驗保持相同的數學引擎、可見域、第三刻度與敏感度門檻。2.6.0 改刻度與遮擋判讀，2.6.1 另處理淺色軸、上移的負號和同色方程式。[逐題證據](../backend/research/evidence/ocr-26-20261213/)包含凍結時間、條件、模型雜湊、預測與拒答原因。所有百分比均為本批樣本結果。

### 換書首測與同圖回放

第三批為 [OpenStax Algebra and Trigonometry 1e §11.1](../backend/research/books-external/README.md) 的五張不同圖。先按版面、方程式、可見域和授權篩選，固定整圖三倍、順序及問句。推論只拿圖檔和問題。保存全批結果後核對圖檔雜湊、五組原式解和十個查值。Codex 取材及複算，仍缺獨立教師核對。三批的圖號各自從 001 開始。

| 樣本 | 首次或前版 | 2.6.1 同圖回放 |
|---|---|---|
| [Matematica C3 兩張](../backend/research/evidence/ocr-26-20261213/final-open/summary.json) | 2.5.1 自動答對 6/6 | 6/6，超範圍 15/15 安全拒答。沿用鎖定版本，open-010 雜湊不同排除，另 1 張不計分 |
| [原三種變體](../backend/research/evidence/ocr-26-20261213/final-open/stress.json)和[追加六種](../backend/research/evidence/ocr-26-20261213/final-open/additional.json) | 2.5.1 分別為 18/18、15/36 | 18/18、30/36，錯答 0。第一張 80% 與第二張 JPEG 85 各拒答三題 |
| [Elementary Algebra 五張例題](../backend/research/evidence/ocr-26-20261213/final-independent/summary.json) | 2.5.1 交點判斷 4/5、查值配對 4/5 | 4/5、4/5，失敗圖不同，兩項同時通過 3/5 |
| [Elementary Algebra 三張習題](../backend/research/evidence/ocr-26-20261213/final-transfer/summary.json) | 2.5.1 交點判斷 1/3、查值配對 1/3 | 3/3、1/3。兩張陡線的查值擾動跨度約 0.228、0.248，超過 0.2，不報該條線的值 |
| 另一本書五張 | [2.6.0 首次盲測](../backend/research/evidence/ocr-26-20261213/test-external/summary.json) 交點與查值皆 0/5，全數拒答 | [2.6.1 看過失敗後重測](../backend/research/evidence/ocr-26-20261213/final-external/summary.json) 交點判斷 4/5、查值配對 4/5。第三張原點與斜線重疊，未通過原點檢查 |

交點含正確判斷共同可見範圍無交點。無 A/B 圖例時，兩條不同線的 y 排序後都符合容差才算通過一組。不能把單條答對算成一組，也不能把同圖三題視為三張圖。新書首測後已用於開發，4/5 不代表未知教材。以上為電子圖，沒有手機翻拍或臺灣課本普查。

### 新合成圖配對

兩個 v5 種子各 52 圖，40 張範圍內各三題，另 12 張各一題應拒答。合成圖依舊使用專案產生器。配對比較的資料雜湊相同。下表所有版本的已答錯誤數為 0，超範圍皆 12/12 安全拒答，舊版答對而新版失去的題數均為 0。

| 種子與角色 | 2.5.1 | 2.6.0 | 2.6.1 |
|---|---|---|---|
| 20261227 首輪封存 | [49/120](../backend/research/evidence/ocr-26-20261213/holdout-before/summary.json) | [77/120](../backend/research/evidence/ocr-26-20261213/holdout-after/summary.json) | [回放 79/120](../backend/research/evidence/ocr-26-20261213/holdout-patch/summary.json) |
| 20261228 最終版新封存 | [69/120](../backend/research/evidence/ocr-26-20261213/fresh-before/summary.json) | 未跑 | [78/120](../backend/research/evidence/ocr-26-20261213/fresh-patch/summary.json)，65% |

兩輪改進分別為 28 題與 9 題。第二輪新舊程式在推論前均固定，與前批封存的圖檔和家族識別碼重疊數均為 0。可校準軸的圖由 25/52 升至 29/52。最終版新封存仍有 42 題未答，其中 33 題與刻度有關，8 題查值、1 題交點未通過穩定性檢查。未達研究自訂 80% 目標，與比賽評分分開解讀。開發用 20261227 dev 另計，2.5.1 到 2.6.0 為 20/48 到 33/48。

### 重算與重現

在 backend 目錄執行 `python3 research/verify_ocr_26.py` 可離線核對兩輪配對、教材重計分和變體總數。此工具重計合成圖逐題 CSV，沒有重新產生真值。每批的預測保留 gzip 壓縮。下列為另建輸出重新預測的步驟，取教材須連網，已有相同圖片時跳過取圖。不要將重新跑過的資料稱為新盲測。

```sh
export PYTHONPATH=.
py=.venv/bin/python
D=$(mktemp -d)
"$py" research/books-external/fetch.py
"$py" research/books-external/run.py research/generated/books-external "$D/books"
"$py" research/score_books.py "$D/books" research/books-external/spec.json
"$py" -m scripts.generate_data_v2 --suite v5 --seed 20261228 --split holdout --output "$D/fresh"
"$py" -m scripts.freeze --seed 20261228 --manifest "$D/fresh" --config "$D/freeze.json"
"$py" -m scripts.evaluate --manifest "$D/fresh" --freeze "$D/freeze.json" --runs "$D/runs" --run-id repeat --condition B
```

原始第二輪凍結另加 `--dev` 指向 20261227 dev 與 `--compare` 指向 20261227 holdout 做隔離比對。兩舊版與 2.6.1 推論當時的凍結來源僅 app/vision.py 相異。在 backend 以 `patch -s -o "$D/vision.py" app/vision.py < research/evidence/ocr-26-20261213/holdout-before/restore-vision.patch` 取得 2.5.1 的副本。改用 holdout-after 並另取輸出檔名可還原 2.6.0。兩個副本已核對凍結雜湊。

### OpenStax 變體與展示版本

另對上述 13 張 OpenStax 原圖各做兩次單獨轉換。固定程式後以 [book_variants.py](../backend/research/book_variants.py) 先鎖定[全部輸入](../backend/research/evidence/ocr-26-20261213/variants/variants.json)，完成所有預測再使用原題、原容差計分。變體目錄的 freeze.json 引用原圖和原題，變體圖雜湊以 variants.json 為準。

| 同圖條件 | 交點判斷 | 兩線查值配對 |
|---|---:|---:|
| 原圖回放 | 11/13 | 9/13 |
| LANCZOS 縮至 90% | 7/13 | 6/13 |
| JPEG 品質 95 | 6/13 | 6/13 |

轉存仍會造成明顯退步。三批各用原始圖轉換，沒有將多個條件串接。這組與 Matematica C3 的 30/36 題分母不同，不可合併。追加變體評測後未再調整辨識。

現場面板改讀 fresh-before 與 fresh-patch。封存後端程式清單中，只有負責呈現舊報告的 app/evaluation_summary.py 在驗收時改動。vision.py、intent.py、math_engine.py 和其他凍結來源均與 fresh-patch 一致。舊封存維持原樣。若要完整復原 2.6.1 推論時的環境，請在獨立 backend 副本目錄套用 `patch -s app/evaluation_summary.py < research/evidence/ocr-26-20261213/restore-panel.patch` 後核對清單。原始的變體腳本也會檢查此檔雜湊。依三批 README 取圖後在該副本執行 `PYTHONPATH=. .venv/bin/python research/book_variants.py research/generated "$D/variants"`，輸出資料夾須尚未存在。

## 12 月 15 日決賽追加驗證

海報與工作台評測面板仍引用上節的 2.6.1 封存。以下為 Codex 在 macOS、Tesseract 5.5.2 執行的獨立補充紀錄。程式以 3affee5 為基準，在密格線處只對原像素與該列中位數均小於 160 的位置嘗試接回相隔至多兩個像素的直向筆畫。刻度殘差、可見域和數學穩定度門檻不變。未使用教師標定、雲端模型或真人資料。

**新教材先看失敗。** [來源、取樣與授權](../backend/research/books-final/README.md)記錄 OpenStax 兩張圖的篩選和圖說誤植。取材與推論分開，以圖檔、程式、設定、題目及計分規格雜湊[先凍結](../backend/research/evidence/finals-20261215/books-final/freeze.json)，兩圖一次預測後才比對原式。交點判斷 0/2，雙線查值配對 0/2。[六題皆待核對](../backend/research/evidence/finals-20261215/books-final/summary.json)。第一張未通過線形檢查，第二張另有雙軸校驗失敗。這反映辨識限制，圖上的原式本身是直線。兩張同一出版社，標記與原式均保留，尚缺教師獨立複核。沒有依結果再調辨識，不併入下表。

**已看過的教材。** [輸入清單](../backend/research/evidence/finals-20261215/variants/variants.json)逐張核對舊檔 SHA-256。每種條件各 13 張，使用相同原題與主刻度 10% 的容差。兩線查值必須辨識出兩條不同的線，兩值按大小配對都對才算一組。

| 13 張開發圖 | 交點判斷，2.6.1 → 本次 | 雙線查值配對，2.6.1 → 本次 |
|---|---:|---:|
| 原圖 | 11 → 11 | 9 → 9 |
| 縮至 90% | 7 → 8 | 6 → 6 |
| JPEG 品質 95 | 6 → 7 | 6 → 6 |

兩項改善都來自同一張習題 transfer-002。兩個變體原本都讀不到 x 刻度，現在可估交點約 (0.97, 2.00)。陡線查值仍因不穩定而拒答。這些重測只說明特定格線遮擋有改善。

**同產生器另抽的合成圖回歸。** [原版](../backend/research/evidence/finals-20261215/old/summary.json)與[整合版](../backend/research/evidence/finals-20261215/now/summary.json)均先凍結，使用同一批 v5，種子 20270103，與海報的 20261228 比對圖族和影像雜湊均無重複。每版 40 張 × 3 題，答對 78/120、已答錯 0、未答 42，逐題對錯相同。另有範圍外 12/12 拒答。成功率同為 65%，未達自訂的 80% 目標。與海報答對數碰巧相同，兩批不可混算。已有多輪 v5 開發經驗，不能視為全新圖型的泛化證據。本次僅執行 B，未重跑直接 VLM。

### 離線複核與重現

在 backend 執行 `python3 research/verify_finals.py` 可核對封存的合成題 CSV、預測檔指紋、教材計分和變體輸入。原始舊批另用 `python3 research/verify_ocr_26.py`。下列為重做推論，輸出到新目錄。先依各批 README 以 fetch.py 取得有授權的圖片，已有圖檔時不必重抓。重跑屬回放。

```sh
export PYTHONPATH=.
py=.venv/bin/python
D=$(mktemp -d)
"$py" research/books-final/run.py research/generated/books-final "$D/new"
"$py" research/score_books.py "$D/new" research/books-final/spec.json
"$py" research/book_variants.py research/generated "$D/variants" --replay
for seed in 20261228 20270103; do
  "$py" -m scripts.generate_data_v2 --suite v5 --seed "$seed" --split holdout --output "$D/set-$seed"
done
"$py" -m scripts.freeze --seed 20270103 --manifest "$D/set-20270103" --compare "$D/set-20261228" --config "$D/now.json"
"$py" -m scripts.evaluate --manifest "$D/set-20270103" --freeze "$D/now.json" --runs "$D/runs" --run-id now --condition B --workers 3
```

配對時先在 3affee5 的獨立工作區用相同資料做 old 的 freeze，再在整合版做 now 的 freeze，兩份完成後各自在相應工作區執行 evaluate。old 與 now 的程式清單差在 app/vision.py 及合成語音走查腳本，後者不參與圖表推論。保留原始預測的 gzip，雜湊針對解壓後的內容。評分規格只供研究目錄使用。
