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
