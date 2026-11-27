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
Intent: intent=overview|list_series|read_y|intersection|clarify|unsupported|last_result_component, series_ids:array, x:number|null, component=x|y|null, domain=visible_only, needs_clarification:bool, clarification_question:string|null. read_y 要一系列與有限 x；intersection 兩個不同系列；last_result_component 要同 scene 最新已確認結果。只有 schema 通過才調用數學函式。
Result: result_id, scene_id, intent, status=answered|no_visible_intersection|uncertain|unsupported|needs_clarification|needs_review|out_of_domain|error, values:{x:number|null,y:number|null,series_id:string|null}, sensitivity:{x_range,y_range}|null, display_text, speech_text, precision, reason_codes[], evidence_ids[], source_mode, timing_ms, version. no_visible_intersection 是有效分類，不附虛構座標；未回答時 values 均 null；拒答與服務 error 在評測區分。UI 直接呈現 display_text；speech_text 由同一個數值模板生成。任何疑義不要把模型自信數字當證據。

## API 路由
| 方法 | 路徑 | 責任 |
|---|---|---|
| GET | /healthz | 服務存活，無秘密；不等於模型連通 |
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
- `GET /v1/capabilities` 回可用 OCR、候選、意圖、ASR 與 TTS。它表示設定和本機依賴可用。外部模型的健康狀態須以該服務真實呼叫驗證。
- `GET /v1/examples` 回範例清單，`GET /v1/examples/{id}` 回 PNG。前端接著用 `POST /v1/scenes` 上傳同一張圖並解讀。所有場景操作回 `SceneResponse` 或公開的 error envelope。
- 證據 ID `image` 為重編碼原圖，`mask-1`、`mask-2` 為辨識色罩，結果附可點查的 evidence IDs。證據、場景及語音回應使用 `Cache-Control: no-store`。
- 教師校正接收 `TeacherInput`，包含圖框、各軸 2–12 個刻度、每線兩個像素點、修正原因與確認。以新的場景識別碼和 `parent_scene_id` 回傳，沿用原圖的到期時間。刪除任何衍生場景會刪除同一圖族的場景、圖像和問題結果。
- 問答由前端帶上一個結果 ID，後端只取同場景、同 session 的已保存結果。TTS 接收 `scene_id` 和 `result_id`，讀該筆驗證過的文字並回 WAV。ASR 的 multipart 欄位為 `audio`。
- 可選雲端候選和意圖僅在工作台明確同意且後端已設定時啟動，使用 `X-GraphVoice-Use-Provider: true`。雲端候選與本機刻度、ROI 分別留痕，接受自動模式的判斷仍使用本機量測。
