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

## 桌面與選用金鑰

桌面程式僅供可信任的單人電腦。隨機埠、分頁 UUID 與同源檢查不能防止同機惡意程式。第一頁是否完成只保留在 React 狀態，重新整理即重設。金鑰欄位與表單分離且不命名，關閉自動完成。使用原生密碼欄並阻止複製、剪下，降低輔具直接讀出金鑰的風險。瀏覽器仍可能提示儲存，請拒絕。暫存後清空輸入欄，程式不寫瀏覽器儲存空間或設定檔。限本機後端記憶體有效最長 30 分鐘，到期失效並定期移除。離頁刪除可能未送達，建議主動清除並退出。不可保證瀏覽器密碼管理器、剪貼簿、交換檔及休眠映像沒有副本。

只有同意才允許外部請求，資料內容見[操作指南](desktop.md)。後端固定使用 OpenAI Responses API，停用重導向與環境代理，設定 `store: false`。不據此保證第三方完全不留資料。金鑰不用於錄音或朗讀。執行中請求無法撤回，次數上限無法保證金額。錄音在轉寫期間使用本機暫存檔，正常結束後清理。

### 桌面語音設定權限

只有按下按鈕才會要求系統變更。後端限定桌面、本機回環、同源與指定標頭，不接受查詢參數或請求內容。程式不收管理員密碼。Windows 變更系統功能需要管理員權限，因此只用 RunAs 提權執行固定的 `Add-WindowsCapability -Online -Name Language.TextToSpeech~~~zh-TW~0.0.1.0`，由 Windows 取得語音，沒有傳送圖表或金鑰。授權由系統處理，逾時或離頁不能保證已啟動的安裝停止。Windows 安裝逾時會阻止同一程式再發起安裝，重新整理分頁也不解除。Windows 實機提權、拒絕與斷網尚未驗證。參考 [Microsoft 功能清單](https://learn.microsoft.com/en-us/windows/deployment/update/optional-content)與 [DISM 指令](https://learn.microsoft.com/en-us/powershell/module/dism/add-windowscapability?view=windowsserver2025-ps)。

macOS 只透過固定的 /usr/bin/open 開啟系統設定，由使用者自行選擇下載項目。Linux 不呼叫系統指令。

## 網頁版信任邊界

- 共用密碼只授予本次展示使用權，無學生帳號或身分保證。Next 伺服器保護頁面，FastAPI 獨立保護每個 API，包括範例、讀圖和語音。請求來源須符合 HTTPS Host，寫入操作必須帶精確 Origin，拒絕錯誤或重複 Origin 及非同源的 Fetch Metadata。一般同源 GET 可不帶 Origin。不允許跨域 CORS。
- 密碼使用固定長度 SHA-256 摘要做 constant-time 比對，錯誤訊息不回顯輸入。缺少密碼或簽章金鑰直接停用服務。每實例同 IP 連續錯誤達 20 次後同一來源在該 60 秒視窗內回 429。來源使用 [Vercel 轉送位址](https://vercel.com/docs/headers/request-headers#x-vercel-forwarded-for)，缺少時用連線端。記憶體最多保留 4096 筆來源計數，跨實例或回收後無一致保證。
- Cookie `__Host-graphvoice` 採 HttpOnly、Secure、SameSite=Strict、Path=/，無 Domain。內容為到期時間（Unix 奈秒）、128 位元隨機登入識別碼及兩者的 HMAC-SHA256。登入預設 12 小時，通過驗證且剩不到一半時續期，登入識別碼不變。已複製的 cookie 在原到期前仍可重用及續期，改密碼要求舊工作階段立即失效時須同步輪換簽章金鑰並重新部署。
- 簽章場景和回答是可讀的 base64 資料，簽章只驗證完整性。簽章區分登入、場景與回答三種用途，後兩者綁定已驗章的登入識別碼，重新解鎖時更換。場景另檢查分頁 UUID、圖號和建立時間，回答比對圖號及結果 ID。分頁內保留送出圖、遮罩及最近 30 筆回答 token，換圖、清除或 401 時移除。重新載入後不再持有原分頁資料。後端沒有持久化圖檔或撤銷清單，清除無法使已另存的有效副本立即失效。勿轉傳 cookie、token、請求內容或瀏覽器錄製檔。
- 網頁版原圖只送本站 FastAPI。確認送出的錄音與目前圖表的線名、要求朗讀的已簽署答案由後端傳給 OpenAI。若規則看不懂或認為問句缺資訊，候選意圖可能傳送短問題、線條名稱、代號與顏色、支援題型、場景 ID，以及同圖上一題的題型、線條代號與 x（不含答案）。請在操作前揭露這些用途與 AI 合成語音。不要輸入學生個資或私有教材。Responses 設定 `store: false`，第三方資料處理仍依其[資料政策](https://developers.openai.com/api/docs/guides/your-data)。
- 上傳的暫存檔隨請求結束清理。禁用 Uvicorn access log，不輸出密碼、金鑰、原始第三方回應或使用者內容。平台仍可能保留路徑及請求中繼資料。查看[部署與驗收](deployment.md)。

摸圖練習的鏡頭影像只在瀏覽器記憶體內處理，不上傳、不錄影。停止練習、離開頁面、載入失敗、畫面停住或處理太慢時都會關閉鏡頭，由瀏覽器測試核對。學生對各種教法的反應只留在該分頁，按「換一位學生」或關閉分頁即清除。
