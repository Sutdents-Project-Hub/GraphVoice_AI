# 安全、身份與隱私

## 適用原因

本專案 concerns：ai, external-api, uploads, personal-data。

## 必須確認

- 身份、角色、允許與拒絕邊界，以及敏感操作的可信任執行端。
- 個資或學生資料的來源、最小蒐集、用途、保存、刪除、去識別與公開展示限制。
- Secrets 只存在本機忽略檔或部署平台，不進入前端、文件、log 或 Git。
- 驗收需涵蓋未登入、越權、錯誤輸入與資料外洩情境。

## GraphVoice_AI 安全與隱私契約
P0 本機 loopback，無正式帳號及權限主張；依 session 隔離場景、只准本機已驗證 origin、請求限額、檔案白名單、真實內容檢查與解碼上限、拒絕路徑和遠端 URL，避免 XSS／prompt injection（圖像與逐字稿為不可信資料，不執行模型輸出）。不讓 key、外部 API response、gold label 透過前端、log 或 debug endpoint 外洩。語音開始前說明傳輸，使用者確認錄音後才送 ASR、轉錄後確認文字再提問；不保存私人錄音。第三方服務用途、來源及條款需事先核對。無登入本機版不可直接公開網路；公開部署另行設計 auth、rate limiting、consent、刪除與費用限制。未成年人或 BLV 形成性測試需校方程序及知情同意，不捏造訪談，不在 repo 留原始個資。

## 本機驗證

API 實測拒絕錯誤 Origin、其他 session 的證據、無效 PNG 及超限上傳。圖像白名單是單張 PNG／JPEG，限 10 MiB、12 MP、最長邊 4096 像素；重編碼時移除 metadata。音訊大小限 8 MiB／30 秒，核對 MIME、檔頭與解碼器。朗讀只使用已保存回答。開啟服務時使用 `--no-access-log`，避免輸出含場景識別碼的請求路徑。
