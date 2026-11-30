# 技術實作規格（供 Codex／Claude Code）
狀態：本機 P0 已實作。下文保留早期設計與門檻，實作證據及差異記在末節。參照原計畫六至十、十二至十三章。

## 選型及目錄
- web：Node.js 24 LTS、Next.js App Router、TypeScript、pnpm；語意化 HTML、CSS、原生表單與 MediaRecorder、HTMLAudioElement／speechSynthesis；Vitest + Testing Library + Playwright + axe-core 作測試。避免大量依賴。
- backend：Python 3.12（實際依賴 wheel 相容後鎖定）、FastAPI、Pydantic v2、Uvicorn、NumPy、opencv-python-headless、Pillow、Matplotlib、pytesseract/Tesseract 作 OCR 候選、httpx 或官方模型 SDK、pytest、Ruff、mypy；版本安裝後以可重現 lock / constraints 固定。Python 3.14 為本機初始化環境，不代表 OpenCV 等依賴已測過。
- 無資料庫、登入、CMS、worker、GPU 或特殊硬體的 P0 必要性；不建空元件。根目錄 `compose.yaml` 只作可選本機容器啟動（`backend/Dockerfile`、`web/Dockerfile`），不是部署設定。採本地 API + ephemeral session，前端與後端分根目錄。
```text
web/
  package.json, pnpm-lock.yaml, .env.example
  app/ (page, layout, styles), components/ (Upload, GraphSummary, Query, Audio, Evidence, Teacher)
  lib/ (api, types, session, audio), tests/, e2e/
backend/
  pyproject.toml, requirements.lock, .env.example
  app/ (main, settings, routes, schemas)
    vision/ (quality, plot_box, ocr, ticks, segment, fit)
    math_engine/ (calibration, intersection, read_y, sensitivity, domain)
    services/ (scene, intent, providers, audio, store, responses)
  prompts/, scripts/ (generate_data, evaluate, compare, freeze, report)
  tests/ (unit, integration, fixtures), research/ (manifest, runs, generated)
docs/
```
目錄僅在對應實作開始後建立。評分端 truth 只由 generate/evaluate scripts 存取，app/ 不可 import；前端從 OpenAPI 或 schema 生成型別，禁止兩邊各自猜 schema。若對 Tesseract/Node/Python 版本不相容，記錄具體證據後調整，勿換成來源未核對模型。

## 流程與模組
```mermaid
flowchart TD
  A["圖像上傳、驗證及去 metadata"] --> B["OCR/VLM 候選、圖框定位"]
  B --> C["CV 色域、像素抽點及擬合"]
  C --> D["獨立刻度校驗、域及敏感度"]
  D -->|通過| E["不可變 scene"]
  D -->|不通過| R["拒答或教師核對"]
  R -->|人工確認並留痕| E
  U["錄音 ASR 或文字"] --> I["白名單 intent + schema"]
  E --> M["確定性數學引擎"]
  I --> M
  M --> O["固定數字模板、證據與可停止語音"]
```

### 1. 輸入
以 Pillow 解碼、EXIF 方向轉正、重編碼且移除 metadata，僅接受真實 PNG/JPEG、單圖；建議 max 10 MiB、12 MP、最長邊 4096（初始限值，實測修訂）。拒絕解壓炸彈、動圖、遠端 URL、SVG/HTML。對外 API 使用縮圖/裁切時保存比例與原始像素座標映射，不能無聲降低精度。以正規化原圖 SHA256 及 session/scene UUID 追蹤。
### 2. 圖框與候選
灰階、投影/Hough、長水平垂直邊與格線候選，依幾何、框內高彩色區與 OCR 分布找 plot_box；版型閾值使用開發集。OCR 優先局部裁切和數字 whitelist；輸出 raw text, bbox, confidence, engine, alternatives，保留負號與小數點。VLM 只提供候選軸名、刻度位置、legend、非支援型態，不讓它輸出精確答案或直接核准。圖框/刻度須與 CV 位置匹配；軸刻度去重、單調、足夠跨度；跨區文字不得當刻度。單位缺失記 null。
### 3. 校準（雙軸獨立）
選兩個相距至少圖框軸寬/高 50% 的刻度點作初始規則；pixel u/v 與 value 對應 a=(v2-v1)/(p2-p1), b=v1-a*p1。x 像素向右、y 像素向下所以常見 y.a<0；逆向軸無明確證據則拒答。以第三個未參與擬合的刻度驗證，初始 residual threshold = 0.1×主刻度間距；再檢查其他可讀刻度、對數/斷裂特徵、順序、格線位置；至少每軸三點。若採更多點重擬合，保留原獨立檢查結果與每點殘差。共同 OCR 倍率錯誤仍可能通過，需封存真值評測。實例 u=80→x=0、u=480→10，v=440→y=0、v=40→10，(320,240)→(6,5)。不得默認原點。
### 4. 兩條線分離
只在圖框資料區做 HSV/Lab 色彩聚類、飽和度及背景排除，根據圖例小色塊與線群配對；不寫死紅色=f。先做連通元件、去噪，再按 u 分桶取每列中位數中心；排除格線/圖例/軸、保存遮罩和抽樣點。使用 RANSAC（固定 seed）/robust residual 先濾離群，再最小平方或正交距離驗證直線；轉資料座標後擬合 y=m*x+b。初始門檻：每系列 x 方向有效跨度 >=圖框寬 25%、有效列 >=50、90% 中心點垂直/正交殘差不超過 3 px（依線寬與開發資料凍結），另測局部轉折、垂直、遮擋與近水平。不得因高 R² 放行折線，水平線用殘差不用 R² 單獨判定；重合第二色不可見即拒答。只允許可解釋的交點附近短缺口（開發集訂門檻），不得任意補線。
### 5. 可見域
每條線保存由可信支持點構成的 x interval(s)，不能僅取整張圖框 xmin/xmax；若長缺口，分段或拒答；圖框與 y 可見域裁剪。取交集求交點可查域；read_y 同時檢查 x、y、有效支持。沒有域交集則圖內未見共同交點或不可判定，依幾何品質決定。
### 6. 確定性數學引擎
read_y=m*x+b；intersection=(b2-b1)/(m1-m2), y=m1*x+b1。檢查有限值、代回、軸界與可信域；不能以代回證明原圖解析正確。近乎平行使用標準化域及擾動而非固定原單位斜率差：以開發集凍結的 px 誤差（至少 ±1 px、加上刻度殘差/抽點殘差與線寬）對校準錨點與抽點進行固定 seed 的 bounded perturbation（例 100 次，含端點極端情況），重擬合及運算。若交點類型變化、跨邊界、範圍跨度超過 0.2×該軸主刻度（起始門檻），回 uncertain；若穩定圖外，只稱圖示共同可見範圍無交點。完全平行/重合的圖像估計不能宣稱數學精確。輸出 min/max 敏感度範圍，非信賴區間；凍結設定，記錄 seed/次數。四捨五入由刻度與敏感度決定、保留可評分 raw number，不播報假精確值。無可信數字時回 null。
### 7. 問句處理
先規則處理標準語句及數字/負號/小數；其餘交 LLM 只輸出 Intent schema。對來源中「負二」「另一條」「上面那條」「那個點的 y」「第二個交點」作明確測試；同圖上一個已確認 intent 與 result ID，換圖立即失效。系列名稱不明時穩定 A/B，不能按顏色猜名稱。拒絕未知 intent、任意 code、超範圍參數；不執行模型文字。數字由 engine 物件生成 template；LLM 不可重新生成答案數字。
### 8. 教師校正
校正圖框／刻度／系列，記錄前值、後值、來源與 reason、時戳，重新執行品質與域檢查；以 teacher_prepared 狀態、新 scene_id、parent_scene_id 保存。兩刻度只能教師明確核對後使用，附缺少第三驗證的品質提示。自動測試不得自動呼叫教師模式。
### 9. 例外與生命週期
每階段失敗採明確 reason code，保留原圖與證據供教師，前端顯示可恢復訊息；外部 timeout 30s 初始值、最多一次瞬時重試，避免費用失控；取消則停止播放/錄音、放棄舊請求，避免 stale result；不把 provider 回覆直接作 HTML。

## 本機實作差異

- 依賴實際鎖定於 `backend/requirements.lock` 和 `web/pnpm-lock.yaml`。已用 Node 24.16.0、Python 3.13 和 Tesseract 5.5.2 驗證。這台機器已有相容的 Python 3.13；以它代替初稿中的 3.12。
- `app/vision.py` 使用灰階形態學找完整矩形或左下 L 型軸，從軸邊刻度凹凸找數字 ROI，再由 Tesseract eng LSTM 讀字。取最外兩個錨點，逐一檢查其餘候選，同時檢查單調、跨距和辨識可靠性。以色相群、各欄中位數、殘差及可見欄連續性擬合，遮擋只允許有另一色重疊的短缺口。內外圖例依短色段與同色線條配對，取得可靠 OCR 讀值才確認名稱。低飽和油墨走另一組顏色門檻。兩種版型均要檢查圖框、刻度與線條品質。
- 圖框定位同時檢查矩形與 L 型候選。同一個矩形的左軸和下軸視為同一資料區。主圖與內嵌圖框並存、或有其他明顯不同的主圖框時，要求換圖或人工核對。十字軸、無明確左下軸、小字重疊及遮擋仍可能要求核對。
- `app/math_engine.py` 以 256 組確定性端點極端擾動量測交點敏感度，讀值計算 64 組。程式檢查擾動後分類與域界，交點敏感度門檻為 0.2 × 主刻度。此範圍表達參數擾動的數值變化。
- 課堂查詢再使用同一組已校驗場景與每線 64 組端點擾動，比較指定 x 的兩線高度、斜率大小或絕對陡度，以及查單線與 x 軸或 y 軸的交點。比較以擾動區間驗證排序。區間重疊時，保留可單獨驗證的值與範圍，高低及差值維持未確定。個別高度超過主刻度 0.2 倍的擾動門檻，或超出可見域，則要求核對。交點跨越可見域邊界時回覆不確定。
- 本機 ASR 使用 whisper.cpp 多語 base，配合繁中數學提示詞。模型逐字稿保留原文，使用者確認後才轉成問題。macOS 朗讀使用系統中文音色，瀏覽器取可用的本機中文聲音。OpenAI 候選可核對同位置的本機證據，品質閘門與運算由本機執行。
- 模組聚合在 `backend/app/{vision,math_engine,intent,scenes,providers,schemas,main}.py`。研究腳本在 `backend/scripts/`，只有研究評分端讀取真值。新舊封存版型與支援界線見[研究評測](research-evaluation.md)。
- `app/evaluation_summary.py` 從明列的封存清單讀取聚合摘要，回傳 Pydantic 型別與檔案雜湊。工作台持有的資料為圖表查詢與公開評測，兩者生命週期獨立。
