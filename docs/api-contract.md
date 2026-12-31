# API 與資料契約
狀態：本機已實作；所有命名與型別由後端 Pydantic 為單一來源，生成 OpenAPI/TypeScript，契約測試防漂移。

## Scene v1
欄位：schema_version, scene_id (UUID), session_id (opaque), image_sha256, input_mode=image_only|teacher_prepared, parent_scene_id|null, parser_version, created_at, plot_box_px={left,top,right,bottom}, image_size={width,height}, axes={x:Axis,y:Axis}, series:Series[], evidence:Evidence[], quality:Quality, supported_queries:string[], corrections:[Correction], versions={config_hash,model_id,prompt_version,ocr_version}.
Axis: scale=linear|unknown|unsupported, label:string|null, unit:string|null, anchors:[{pixel:number,value:number,evidence_id}], independent_checks:[{pixel,value,residual,evidence_id}], mapping:{a,b}|null, main_tick:number|null, domain:[min,max]|null. 至少三點的 image_only gate 在 quality 檢查。所有值 finite、domain min<max；null 代表未知，不預設 0。
Series: id=series_a|series_b, display_name, name_status=confirmed|temporary, color_hex, family=nonvertical_line|unknown, estimate:{m,b}|null, visible_x_intervals:[[min,max],...], fit_residual_px, point_count, evidence_ids, quality_status. 不直接寫原題 exact equation。
Evidence: id, kind=plot_box|ocr_tick|legend|mask|sample_points|fit|quality_check, bbox_px|null, source=ocr|vlm_candidate|cv|teacher, raw_text|null, numeric_candidate|null, artifact_id|null, metadata. 只暴露場景所屬 session 可取的安全影像證據；不回傳 token、原始第三方回應或評分真值。
Quality: status=ready|needs_review|rejected, reason_codes[], measured:bool, axis_checks, separation_checks, fit_checks, config_version, threshold_results；不能使用無校準百分比。
Correction: field_path, old_value, new_value, reason, confirmed_at；不填未取得的教師身分。
所有欄位的 examples 均 synthetic/design_example，不得在實際 parser 內當預設。

## Intent / Result
Intent 包含 `overview`、`list_series`、`read_y`、`intersection`、`last_result_component`、`compare_at_x`、`compare_slope`、`axis_intercept`、`clarify` 與 `unsupported`。欄位 `series_ids`、`x`、`component`、`slope_mode`、`domain=visible_only`、`needs_clarification` 和 `clarification_question` 由 schema 驗證。單線查值須帶系列及有限 x，交點、比較高低和比較斜率須指定兩條不同線，指定 x 比較還須帶 x。軸交點須有一條線及 `component=x|y`。斜率比較的 `slope_mode` 可用 `steepness` 比較絕對陡度或 `increase` 比較斜率大小。
Result: result_id, scene_id, intent, status=answered|no_visible_intersection|uncertain|unsupported|needs_clarification|needs_review|out_of_domain|error, values:{x:number|null,y:number|null,series_id:string|null}, sensitivity:{x_range,y_range}|null, display_text, speech_text, precision, reason_codes[], evidence_ids[], source_mode, timing_ms, version. no_visible_intersection 是有效分類，不附虛構座標；未回答時 values 均 null；拒答與服務 error 在評測區分。UI 直接呈現 display_text；speech_text 由同一個數值模板生成。任何疑義不要把模型自信數字當證據。

比較題透過可選的 `comparison` 回傳 `metric=y|slope`、各線 `series_id`、數值、擾動範圍及方向。若比較結論穩定，提供 `higher`、`difference` 和 `difference_range`。區間重疊時這三欄為 `null`。若連單線的數值都無法可靠驗證，整個 `comparison` 為 `null`。軸交點仍沿用 `values.x/y` 和 `sensitivity`，只在穩定可見時有座標。

## API 路由
| 方法 | 路徑 | 責任 |
|---|---|---|
| GET | /healthz | 服務存活，無秘密；不等於模型連通 |
| GET | /v1/evaluation-summary | 唯讀讀取核准封存的評測分母、條件、摘要與凍結雜湊、ASR 配對結果及模型來源 |
| POST | /v1/scenes | multipart image；回傳 scene 摘要、quality、request_id；解析同步或可追蹤作業狀態，不阻塞 UI |
| GET | /v1/scenes/{scene_id} | 取摘要與已驗證資料 |
| GET | /v1/scenes/{scene_id}/evidence/{id} | 取本 session 影像證據 |
| POST | /v1/scenes/{scene_id}/corrections | 明確教師模式，校正與驗證後建新 scene |
| POST | /v1/scenes/{scene_id}/questions | JSON text、上一個 result_id（可省略）；後端維護權威上下文，回 Result |
| POST | /v1/transcriptions | audio multipart；只回 transcript、可能需確認的內容 |
| POST | /v1/speech | result_id 或經驗證的本 session speech_text；回 audio；不接受任意長文濫用 |
| DELETE | /v1/scenes/{scene_id} | 清除場景、對話、影像證據及音訊；冪等 |
HTTP 400 malformed、413 too_large、415 unsupported media、422 schema、404 scene missing/expired、429 budget/rate limit、503 provider failure。可理解的數學拒答是 200 result，不是 server error。錯誤 envelope={error:{code,message,request_id,retryable}}。安全處理：UUID opaque/session boundary；本機 loopback、精確 CORS、檔案限額、拒絕路徑輸入、JSON schema、text escape、請求超時；公開前另審 auth/rate limiting/consent。
reason codes 至少 UNSUPPORTED_GRAPH, UNREADABLE_TICKS, INSUFFICIENT_ANCHORS, NONLINEAR_AXIS, TICK_RESIDUAL, SERIES_AMBIGUOUS, NONLINEAR_SERIES, LOW_SPAN, OUTSIDE_VISIBLE_DOMAIN, UNSTABLE_INTERSECTION, AMBIGUOUS_INTENT, PROVIDER_UNAVAILABLE, EXPIRED_SCENE, INVALID_INPUT。

## 目前的執行介面

- 本機後端 `http://127.0.0.1:8100`。以 `GET /openapi.json` 的 Pydantic 契約生成前端型別。場景及語音端點須帶每個工作台分頁的 UUID `X-GraphVoice-Session`。過期或其他 session 的場景回 404。
- `GET /v1/scenes/{scene_id}/trace` 回傳 `TracePoint[]`，元素含 `x`、`status`、`display_text` 和可空的 `comparison`。通過驗證且有足夠共同可見區間時，回傳最長連續區間的 11 個內點，依 x 遞增排列。其他情況回空陣列。只讀場景，沿用 session、到期及 no-store 規則，不建立 result_id，不呼叫外部服務。只有 answered 且能穩定排序才播放音高。
- 指定 y 反查 x 或線名、數字有歧義時，會以 `clarify` 請使用者重述。讀值擾動超過 y 主刻度的 20% 或跨出圖框時回 `uncertain` 與 `UNSTABLE_READ_Y`，values 不附座標。診斷用的敏感度區間不可當答案顯示。
- `GET /v1/capabilities` 回可用 OCR、候選、意圖、ASR 與 TTS。它表示設定和本機依賴可用。外部模型的健康狀態須以該服務真實呼叫驗證。
- `GET /v1/evaluation-summary` 回傳 `runs`、`model_sources` 與可選的 `asr`，只讀固定白名單中的 `summary.json`、`manifest.json` 並選取公開欄位。未執行的條件標 `NOT_RUN` 且計數為 `null`。對已凍結封存補跑的條件（目前為 v3 的 `A-codex-cli`）只有在補跑紀錄的資料集雜湊與該封存清單相同時才附加，並以 `reason` 說明來源。新合成圖比較採 ocr-26-20261213 的 fresh-before 與 fresh-patch，檢查摘要所列清單雜湊，兩批資料指紋不同時不載入對照新版。缺檔或不符結構的封存略過。摘要介面不含場景、逐字稿、逐題預測及評分真值。
- `GET /v1/examples` 回範例清單，`GET /v1/examples/{id}` 回 PNG。前端接著用 `POST /v1/scenes` 上傳同一張圖並解讀。所有場景操作回 `SceneResponse` 或公開的 error envelope。
- 證據 ID `image` 為重編碼原圖，`mask-1`、`mask-2` 為辨識色罩，結果附可點查的 evidence IDs。證據、場景及語音回應使用 `Cache-Control: no-store`。
- `quality.threshold_results.tick_residual_limits` 是以 `x`、`y` 為鍵的數值物件，記錄每軸校準時實際檢查的絕對殘差容許值，單位與軸相同。自動及教師模式共用，未做獨立檢查的軸省略。
- 自動模式的 `plot_box` 證據以 `metadata.frame_type` 標示 `rectangle`、`l_axis` 或 `cross`（十字軸）。已確認的圖例以 `legend` 證據記錄，配對來自短色段的像素色相及鄰接文字 OCR。
- 教師校正接收 `TeacherInput`，包含圖框、各軸 2–12 個刻度、每線兩個像素點、修正原因與確認。以新的場景識別碼和 `parent_scene_id` 回傳，沿用原圖的到期時間。刪除任何衍生場景會刪除同一圖族的場景、圖像和問題結果。
- 問答由前端帶上一個結果 ID，後端只取同場景、同 session 的已保存結果。TTS 接收 `scene_id` 和 `result_id`，讀該筆驗證過的文字並回 WAV。ASR 的 multipart 欄位為 `audio`。
- 轉寫收 multipart `audio`，可另附最多兩個 `line_names`（目前圖表的線名），只用來提示 OpenAI 轉寫，不改寫結果。
- 轉寫回傳 `text` 原文、`source` 和 `confirmation_hints`。本機語音提示可能請使用者核對同音詞、負號與數字，使用者可自行更正後才作為問題送出。
- 可選雲端候選和意圖僅在工作台明確同意且後端已設定時啟動，使用 `X-GraphVoice-Use-Provider: true`。雲端候選與本機刻度、ROI 分別留痕，接受自動模式的判斷仍使用本機量測。

## 本機分頁 OpenAI 設定

`GET /v1/capabilities` 增加 `session_openai`。下列操作要求本機來源、已開放設定功能、允許的 Origin 和 `X-GraphVoice-Session` UUID。設定只限該來源與分頁。

- `POST /v1/session/openai` 收 `api_key`、`model`（預設 `gpt-5.4-mini`，也可 `gpt-5.4`）與整數 `budget`（1–20，預設 5）。回傳 `config_id`、模型、上限與 `ttl_seconds`，不回傳金鑰，不測試連線。新設定撤銷舊代號，最多同時 16 組。
- `DELETE /v1/session/openai` 成功回應 204。關閉或到期後舊代號失效。無權使用回 403，格式錯誤回 422，容量已滿回 429。
- 建立場景和提問只在 `X-GraphVoice-Use-Provider: true` 且帶有效 `X-GraphVoice-OpenAI-Config` 時才可使用該金鑰。過期或無效代號不切換到管理者金鑰。回應標頭 `X-GraphVoice-OpenAI-Remaining` 與 `X-GraphVoice-OpenAI-Result` 表示剩餘次數與 local、completed、failed 或 inactive。未帶設定代號時沿用既有管理者模式。
- 桌面版錄音端點只接受 44 位元組標準檔頭、16 kHz、單聲道 PCM16 WAV，依實際長度檢查最長 30 秒。桌面專用 `POST /desktop/stop` 要求本次 Origin 和 `X-GraphVoice-Exit: 1`。

## 桌面語音設定

`GET /v1/capabilities` 的 `platform` 在桌面版為 windows、macos 或 linux，其他模式為 null。語音是否可用由瀏覽器檢查。

`POST /v1/desktop/voice/install` 是桌面系統操作，不讀取場景或金鑰，不使用分頁 UUID。要求本機同源 Host 和 Origin、`Sec-Fetch-Site: same-origin` 及 `X-GraphVoice-Voice: 1`，查詢與 body 必須空白。成功回 200 JSON 字串，Windows 為 installed 或 restart_required，macOS 為 settings_opened，僅表示開啟設定的指令成功。未確認語音是否已出現在瀏覽器。Windows 實機尚未驗證。

沿用 error.code，參數錯誤 400、來源不符 403、非桌面 404 VOICE_DISABLED、拒絕授權 409 VOICE_CANCELLED、忙碌 429 CAPACITY、Windows 安裝逾時後再次要求 429 VOICE_PENDING（本次程式執行期間不可重試）、Linux 501 VOICE_UNSUPPORTED、網路或系統失敗 503 VOICE_NETWORK 或 VOICE_FAILED、結果未確認 504 VOICE_TIMEOUT。

## Vercel 網頁版

雲端入口為 `app.cloud:app`，僅接受同源 HTTPS 使用。下列契約獨立於本機 `app.main:app`。型別見 [cloud.py](../backend/app/cloud.py)，工作台以 [api.ts](../web/lib/api.ts) 保留既有函式名稱及參數。正式服務不公開 OpenAPI、桌面管理或分頁金鑰端點。

- `POST /api/unlock` 收 JSON `{"password": string}`。成功回 204 並核發簽章 cookie，密碼錯誤回 403，短時間重複猜測回 429。缺少站點密碼或安全簽章設定回 503。其餘 API 都驗章，未解鎖、竄改或過期回 401。`GET /api/session` 成功回 204。登入預設 12 小時，驗證通過且剩餘時間少於一半時由頁面或 API 以 Set-Cookie 續期。場景及回答綁同次登入識別碼，續期不重設場景的 30 分鐘預設期限。
- `GET /api/healthz`、`GET /api/v1/examples`、`GET /api/v1/examples/{id}`、`GET /api/v1/evaluation-summary` 沿用原格式。設定 OpenAI 後 `GET /api/v1/capabilities` 回傳 `transcription: "openai"`、`speech: "openai"`，`vision_provider`、`session_openai` 均為 false。語音實測狀態另行記錄。
- 場景與語音沿用分頁 UUID 標頭 `X-GraphVoice-Session`。所有 token 僅放在 JSON 內容，禁止放在網址、查詢字串或紀錄。`POST /api/v1/scenes` 收 multipart `image`，回傳 `SceneResponse` 加上 `scene_token` 和 `masks`。後者為以 `mask-1`、`mask-2` 等證據 ID 索引的 base64 PNG 字串字典，未產生時為空物件。原圖留在瀏覽器。讀取證據時先向後端驗章，之後 `readEvidence` 回傳分頁保存的 Blob。既有圖框、刻度與線條座標格式不變。
- 以 `/api/v1/scenes/{scene_id}` 為起點。讀取改用 POST，讀走勢為 POST `/trace`，清除為 DELETE，皆以 JSON 帶 `scene_token`。回傳依序為 `SceneResponse`、`TracePoint[]`、204。POST `/corrections` 另帶 `correction: TeacherInput`，回傳與建圖相同格式，繼承原到期時間，分頁以新場景取代舊場景。
- POST `/questions` 帶 `scene_token`、`text`。追問時另附 `previous_result_id` 與該筆 `result_token`。回傳 `{result: Result, result_token: string}`。後端先用規則解析，圖表已驗證、問題在範圍內，但規則看不懂或認為缺資訊（例如同音錯字、口語說法）時，才把問句送去判讀候選意圖。反查 x、分數、「第一條線」等需要使用者改寫的問法不送。候選須通過程式核對才採用：x 必須是問句說出的唯一數字或同圖上一題的 x；線名須能引用問句原文；疑似漏掉負號時請使用者確認。未通過就維持規則的澄清或拒絕回覆，數值一律由數學引擎產生。
- `POST /api/v1/transcriptions` 以 multipart `audio` 送 16 kHz 單聲道 PCM16 WAV。前端轉檔，後端檢查 44 bytes 標準檔頭及實際長度，最多 30 秒。`POST /api/v1/speech` 帶 `scene_id`、`scene_token`、`result_id` 和 `result_token`，只朗讀後端簽署結果內的文字。回應 WAV。
- 場景或結果簽章錯誤、跨分頁、跨圖或逾期回 404。超過應用大小限制回 413，平台也可能直接拒絕過大的請求。瀏覽器不需讀取 cookie，`unlock` 錯誤及一般 API 的 401 由 `ApiError.status` 傳給介面。詳見[部署與限制](deployment.md)。

## 摸圖練習
兩個端點都收 multipart，圖片限制與既有上傳相同，不建立 scene，不保存圖片。雲端版路徑加 `/api` 並需登入。

- `POST /v1/touch/read`：欄位 `image`。回傳 `status=ready|needs_teacher`、`source=local|reader`、`lesson`、`sheet_svg`、`problems[{code,message,box}]`。`needs_teacher` 時沒有 `lesson` 與 `sheet_svg`，`box` 是正規化後圖片的像素座標，整張圖的問題沒有 `box`。先用本機讀圖。只有本機版帶 `X-GraphVoice-Use-Provider` 且已設定視覺模型時，才把圖送到外部模型提名位置，再由本機核對。網頁不送這個標頭，雲端版永不呼叫模型。
- `POST /v1/touch/board`：欄位 `image`、`x_axis`、`y_axis`（各為 `{min,max,tick}` 的 JSON 字串）。成功回傳 `lesson`、`residuals_mm`、`intersection_shift_mm`、`spoken_summary`。讀不出來回 422，原因代碼見[繩子圖板](../backend/research/board/README.md)。

`lesson` 與 A4 版面（公釐、標記位置）定義在 [lesson.ts](../web/lib/lesson.ts)，後端的 `tactile.py` 與 `board.py` 使用同一份版面，由測試核對。
