# 資料與儲存

## 適用原因

本專案 concerns：ai, external-api, uploads, personal-data。

## 必須確認

- Schema、資料來源、擁有元件、測試資料與 production 資料邊界。
- Migration、seed、刪除、修復、備份與還原方式；不得用不可回復操作處理學生成果。
- Upload、媒體或文件的儲存位置、存取權限、容量、保留期與部署持久性。
- README 與元件文件只記錄安全的資料契約，不放真實資料或 credentials。

## GraphVoice_AI 資料生命週期
P0 不用 DB。上傳先驗證真實類型、重編碼去 metadata，場景存於 backend ephemeral store（TTL 預設及上限 30 分鐘、不跨工作台 session 重用）、容量上限及 session UUID；圖片與音訊不寫公開目錄，音訊轉文字完成即刪除臨時檔；換圖／刪除／TTL／服務重啟清除場景及對話。不得保留學籍、診斷、真實錄音或未授權教材於 repo。工程紀錄不含敏感原始內容。合法公開自製合成圖與實驗結果經審核可保存；受限教材與 consent 資料在 private/。資料 schema 及隔離見 api-contract.md、research-evaluation.md；runtime 只可讀圖與題目，評分 truth 隔離於 evaluator；不建 database、migration 或 production seed。保留必要實驗 manifest、版本和 hash，公開前逐檢。

## 本機實測資料生命週期

已實作記憶體場景家族、產生與刪除，預設 30 分鐘失效，上限 16 個場景／64 MiB 圖像證據，每場景保留最多 30 筆結果。刪除會清除同圖的教師衍生場景。前端取消或換圖可中止未完成請求及釋放音訊。已開始的後端 OCR 如果在斷線後才結束，孤立場景依 TTL 與容量機制清理。轉寫與朗讀的工作檔位於單次請求的臨時目錄。
