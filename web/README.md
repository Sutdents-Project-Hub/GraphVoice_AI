# GraphVoice_AI 工作台

Next.js、React、TypeScript。負責單張圖表上傳、鍵盤問答、軸域與線名、錄音確認、可編輯逐字稿、朗讀及教師核對。FastAPI 提供可驗證場景，頁面呈現同一筆 API 計算及品質證據。

先依 [後端說明](../backend/README.md) 啟動 `127.0.0.1:8100`，再使用 Node.js 24 與 pnpm 11.16.0 執行。

```bash
pnpm install --frozen-lockfile
pnpm dev
```

`NEXT_PUBLIC_API_BASE_URL` 預設 `http://127.0.0.1:8100`。自行變更埠時，也須在後端設定對應的單一 loopback 來源。瀏覽器支援麥克風的條件下，選擇錄音時才請求裝置權限。瀏覽器錄音結果在選擇轉寫前留在該頁面。

```bash
pnpm lint
pnpm typecheck
pnpm test
pnpm build
pnpm test:e2e
```

Playwright 測試使用本機 Google Chrome，並連到已啟動的 FastAPI。完整驗收為 Vitest 2/2、Playwright 6/6，另執行建置、型別檢查與 lint。

API 型別由 Pydantic OpenAPI 生成。更新後端契約後，在此目錄執行 `pnpm generate:api` 並檢查 `lib/openapi.ts` 的差異。瀏覽器測試環境與限制見 [無障礙驗證](../docs/accessibility-ux.md)。編譯產物、瀏覽器測試產物及環境設定均可在本機重建。
