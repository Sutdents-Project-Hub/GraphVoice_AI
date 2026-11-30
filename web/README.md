# GraphVoice_AI 工作台

Next.js、React、TypeScript。負責單張圖表上傳、鍵盤問答、軸域與線名、錄音確認、可編輯逐字稿、朗讀、教師核對、點圖標定與研究證據檢視。FastAPI 提供可驗證場景，前端呈現同一筆 API 計算及品質證據。

先依 [後端說明](../backend/README.md) 啟動 `127.0.0.1:8100`，再使用 Node.js 24 與 pnpm 11.16.0 執行。

```bash
pnpm install --frozen-lockfile
pnpm dev
```

`NEXT_PUBLIC_API_BASE_URL` 預設 `http://127.0.0.1:8100`。自行變更埠時，也須在後端設定對應的單一 loopback 來源。瀏覽器支援麥克風的條件下，選擇錄音時才請求裝置權限。瀏覽器錄音結果在選擇轉寫前留在該頁面。

## 工作台功能

- 教師核對可選擇圖框角點、x/y 軸刻度及兩線端點，再於原圖點選，將位置換算成原圖像素。圖框位置四捨五入到整數；刻度及線段端點保留小數精度。數值欄位仍可用鍵盤編輯，刻度數值由教師輸入，送出前須說明原因並明確確認。校正後以新場景保存，證據區顯示實際回傳的修正稽核紀錄。
- 圖面疊加提供圖框、OCR 刻度候選、擬合線與端點、最新答案與敏感度範圍四個開關。未由 API 提供的證據不會由前端推測補上。
- 問答可使用比較指定 x 的兩線高低、比較斜率及查座標軸交點。ready 場景另提供 10 步鍵盤 x 軸探索；每步使用後端比較值與範圍。雙音提示由 Web Audio API 本機產生，預設關閉，可停止；啟用提示會先停止答案朗讀。
- 「封存評測與消融證據」展開時讀取 `GET /v1/evaluation-summary`，顯示封存分母、條件結果、檔案雜湊、模型來源及 ASR 資料。`NOT_RUN` 計數仍顯示未提供，不視為零。API 失敗可重試。

```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm build
pnpm test:e2e
```

Playwright 測試使用本機 Google Chrome，並連到已啟動的 FastAPI，依序執行（所有測試共用同一個後端）。`e2e/operation-walkthrough.spec.ts` 為只用鍵盤、200% 縮放與無障礙樹的操作走查；若 3215 已有服務（例如 `docker compose up` 啟動的容器）會直接沿用。後端回報 `speech: browser`（容器沒有系統朗讀）時，朗讀案例改以替換的瀏覽器語音 API 檢查選用本機繁中語音、開始朗讀與音調互斥，數學結果仍來自 live backend。必須使用真實 API 回應，不以固定假答案代替數學或評測資料。P1 驗收曾涵蓋非整數視窗縮放下點圖後提交校正、教師稽核、三種新查詢、逐步探索、答案朗讀／音調互斥、評測摘要和展開面板的 320px axe 檢查。

本次 P1 驗證：Vitest 6/6、Playwright 9/9、TypeScript、ESLint 與 Next.js production build 通過。工程 axe 檢查未發現嚴重或重大違規；這些結果不代表真人螢幕閱讀器或視障使用者驗收。完整驗收範圍和限制見 [無障礙驗證](../docs/accessibility-ux.md)。

API 型別由 Pydantic OpenAPI 生成。更新後端契約後，在此目錄執行 `pnpm generate:api` 並檢查 `lib/openapi.ts` 的差異。瀏覽器測試環境與限制見 [無障礙驗證](../docs/accessibility-ux.md)。編譯產物、瀏覽器測試產物及環境設定均可在本機重建。
