# GraphVoice 桌面版｜課前準備

**學生只需一個下載檔。** 本機程式開啟瀏覽器後，圖片辨識、查值、交點、聽圖、教師核對及錄音轉寫都可以離線操作。請使用有圖形介面的電腦與近期瀏覽器。中文朗讀還需要可由瀏覽器確認在本機執行的繁中語音。

## 下載與開啟

從[正式發行頁](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/releases/latest) 的 Assets 選擇對應檔案。GitHub 自動附加的 Source code 是原始碼，學生不必下載。請勿從不明轉載站下載。

| 電腦 | 選擇 | 怎麼開 |
| --- | --- | --- |
| Windows 64 位元 Intel 或 AMD | [Windows x64](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/releases/latest/download/GraphVoice-Windows-x64.exe) | 雙擊 EXE，保留出現的啟動視窗。 |
| Apple 選單 → 關於這台 Mac → 晶片為 M 系列 | [Apple Silicon](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/releases/latest/download/GraphVoice-macOS-AppleSilicon.dmg) | 需 macOS 15 或以上。開啟 DMG，把 GraphVoice 拖到 Applications，再從「應用程式」啟動。 |
| 「關於這台 Mac」顯示 Intel 處理器 | [Mac Intel](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/releases/latest/download/GraphVoice-macOS-Intel.dmg) | 同上，需 macOS 15 或以上。 |
| Linux x86_64 桌面 | [Linux x64](https://github.com/Sutdents-Project-Hub/GraphVoice_AI/releases/latest/download/GraphVoice-Linux-x64.run) | 以 Ubuntu 24.04 為建置基準。在下載目錄執行下方兩行。舊版 glibc、禁止暫存區執行程式的環境可能不相容。 |

```sh
chmod +x GraphVoice-Linux-x64.run
./GraphVoice-Linux-x64.run
```

程式沒有 Windows 發行者簽章。Mac 使用本機臨時簽章，未經 Apple 公證。遇到系統攔截時，請先讓學校資訊人員確認來源及安裝政策，保留安全防護。可改用老師準備好的[本機開發版或容器版](../README.md#本機啟動)，容器版沒有內建轉寫。手機、Chromebook、Windows ARM 和 Linux ARM 沒有專用下載檔。

需要核對下載是否完整時，比對同一發行頁的 `SHA256SUMS.txt`。Windows PowerShell 用 `Get-FileHash .\GraphVoice-Windows-x64.exe -Algorithm SHA256`。Mac 用 `shasum -a 256`，Linux 用 `sha256sum`，指令後面加空格和下載檔名。雜湊比對不等於發行者簽章。

## 課前試一次

1. 啟動後等瀏覽器自動開啟。網址是本機 `127.0.0.1`，每次埠號可能不同。請使用這次開啟的分頁。Windows、Linux 若未自動開啟，可複製啟動視窗印出的網址。
2. 選「相交的兩條直線」，問「兩條線在哪裡相交？」。可試負數查值和「另一條呢？」。數字由刻度校驗與數學引擎計算。接著清除圖表並確認，選「刻度不足的座標圖」，應看到需要教師核對。
3. 要做講義第 13 頁，按頁尾「開啟出題頁」，選 a = −2、b = 1，先手算再下載 PNG。回工作台清除原圖後上傳，最後回出題頁記錄實測。學生與家長收到的講義、圖卡不需更換。
4. 試錄音請允許本次麥克風權限，錄短句後按停止、勾選確認，再轉成文字。轉寫有機會弄錯負號、線名與小數，先更正再送出。沒有麥克風或朗讀語音時，可用鍵盤、文字與手動雙音提示。
5. 用完按頁尾「結束程式」並確認。單關分頁可能留下背景服務，30 分鐘沒有收到請求才會自動退出。若停留太久或原網址已失效，重新啟動程式。更新時先結束舊版，再換下載檔。要移除就移除應用程式或單檔。出題頁另存的 PNG、文字紀錄由使用者自行管理。

## 教師選用 OpenAI

**一般課堂留在離線模式即可。** 不要分發教師金鑰給學生或在投影畫面輸入。只有已獲授權、能接受 API 費用且資料可傳送時，才使用下列功能。

1. 展開「OpenAI 設定（選用）」，輸入自己的 API 金鑰。選 `gpt-5.4-mini`（預設）或 `gpt-5.4`，推理強度固定 low。兩者使用相同的本機校驗。沒有以本專案付費比較兩者的準確率。
2. 設定本次上限 1–20 次，預設 5 次。按「暫存至本機，不測試金鑰」。這一步不送出圖片或呼叫 OpenAI，也不保證金鑰有效。請拒絕瀏覽器或密碼管理器的儲存建議。
3. 每張圖片都要另勾同意才會傳送重編碼圖像以取得刻度候選。每個問題也需另勾同意，只在圖表可用、本機未能解析且題目未超出範圍時才送出文字和有限的線名、識別碼、可查項目及前題狀態。錄音與朗讀不使用這把金鑰。切勿傳送學生個資、未授權教材或敏感資料。
4. 圖片與問題共用額度，已嘗試的外部請求即使失敗也會計次。上限按次計算，無法限制費用金額。模型回覆未通過檢查或服務失效時，保留本機結果或提示核對。已送出的請求不能撤回。
5. 按「清除 OpenAI 設定」即可停用，換模型前也先清除。設定限本次分頁，後端記憶體最長 30 分鐘有效。清除圖表時也會要求清除設定，離頁清除可能因瀏覽器關閉而中斷。共用電腦請主動清除並結束程式。

技術與維護資料見[後端建置說明](../backend/README.md)、[資料契約](api-contract.md)與[操作測試](operation-test-log.md)。
