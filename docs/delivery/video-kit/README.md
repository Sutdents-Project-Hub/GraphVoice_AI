# 作品影片素材包

完成版影片的製作檔在 [video/](../../../video/README.md)：實機錄影、鏡頭與字幕、原創配樂都由腳本產生，可重新輸出。本資料夾是給其他用途（海報、說明書、簡報）的靜態截圖、統計圖與語音片段。

2026-12-01 介面改版後，以本機正式版工作台重新擷取（1440 × 900 視窗、2 倍解析度）。影片長度須為 **2 至 3 分鐘**（官網 FAQ 12）。所有數字都出自 [研究評測](../../research-evaluation.md)，請勿改寫成更強的說法。

## 素材清單

| 檔案 | 內容 | 建議用途 |
|---|---|---|
| `screens/01-首頁.png` | 工作台首頁 | 開場 |
| `screens/02-載入範例與圖表證據.png` | 載入範例，顯示兩軸刻度、擬合線與四個證據圖層 | 說明「先檢查刻度與線條」 |
| `screens/03-交點答案與敏感度.png` | 交點答案與像素擾動敏感度範圍 | 核心功能 |
| `screens/04-負小數查值.png` | 「線 A 在 x 等於負二點五時，y 是多少？」 | 語音／文字查值 |
| `screens/05-比較兩線高低.png` | x = 2 時兩線高低與差值 | 課堂常見問題 |
| `screens/06-鍵盤沿x軸探索.png` | 方向鍵沿 x 軸步進 | 非視覺操作 |
| `screens/07-教師核對模式.png` | 教師點原圖核對 | 自動與人工分開 |
| `screens/08-刻度不足時拒答.png` | 刻度不足的圖被拒答 | 安全拒答 |
| `screens/09-真實課本圖轉教師核對.png` | 開放教科書圖（十字軸）轉教師核對 | 誠實呈現限制 |
| `screens/10-評測表-v3與直接VLM.png` | v3 封存：B 與直接 VLM（A-codex-cli）並列 | 對照實驗 |
| `screens/11-評測表-v5十字軸.png` | v5 封存 68/120、0 錯答 | 新版型驗收 |
| `screens/12-評測表-v1消融.png` | v1 封存與兩個消融 | 「拿掉校驗就會出錯」 |
| `chart-vlm-vs-graphvoice.png` | VLM vs GraphVoice 對照圖 | 對照實驗 |
| `chart-holdouts.png` | 四批封存答對率與 0 錯答 | 成果總結 |

## 模擬使用者聲音（`audio/`）

影片裡「學生提問」的聲音是**合成語音**，不是真人：macOS 唯一的繁中系統語音是美佳，系統朗讀答案也是用她，所以把美佳的音高與共振峰降到 0.8 倍（ffmpeg rubberband），讓提問者和系統回答聽得出是兩個不同的聲音。

| 檔案 | 內容 |
|---|---|
| `01-使用者-intersection.wav` → `01-系統回答-intersection.wav` | 「兩條線在哪裡相交？」→ 交點 (0.36, 0.32) |
| `02-使用者-read_y.wav` → `02-系統回答-read_y.wav` | 「線 A 在 x 等於負二點五時，y 是多少？」→ y 約 -1.6 |
| `03-使用者-read_y.wav` → `03-系統回答-read_y.wav` | 「另一條呢？」→ 線 B 的 y 約 1.27 |
| `04-使用者-compare.wav` → `04-系統回答-compare.wav` | 「x 等於 2 時，哪條線比較高？」→ 線 A 較高 |
| `05-使用者-compare_slope.wav` → `05-系統回答-compare_slope.wav` | 「哪條線比較陡？」被聽成「哪條線比較多」→ 系統說明不支援，**沒有亂給數字** |
| `05-系統回答-compare_slope-更正逐字稿後.wav` | 逐字稿改回「哪條線比較陡？」後的回答：線 A 較陡 |
| `06-使用者-overview.wav` → `06-系統回答-overview.wav` | 「請概述這張圖。」→ 圖形概述 |

使用者片段為 48 kHz、系統回答為 22.05 kHz，都是單聲道 WAV。這組聲音已實際送進本機 Whisper 辨識：6 句中 5 句不更正就答對，第 5 句正好可以拍「聽錯時先看逐字稿、改正再送出」的畫面（證據：[voice-walkthrough-20261201-user-voice](../../../backend/research/evidence/voice-walkthrough-20261201-user-voice/summary.json)）。片尾要註明「提問與回答聲音皆為合成語音」。

重新產生（需先啟動後端）：

```bash
cd backend
.venv/bin/python -m scripts.voice_walkthrough --user-pitch 0.8 \
  --output research/runs/voice-<日期> --save-audio ../docs/delivery/video-kit/audio
```

想讓聲音更低沉可改 `--user-pitch 0.75`；高於 0.85 和美佳原聲太像。

## 錄製

錄動態畫面時，用根目錄的 `開啟展示.command` 啟動工作台。朗讀答案需要喇叭或錄製系統音訊；macOS 使用系統的美佳中文語音。

## 建議分鏡與旁白（約 2 分 40 秒）

| 時間 | 畫面 | 旁白重點 |
|---|---|---|
| 0:00–0:15 | 01 | 看不到圖的學生，要怎麼自己查兩條直線的交點？一般 AI 看圖常會給出精確但沒有根據的數字。 |
| 0:15–0:40 | 02 | GraphVoice 先讀刻度、找出兩條線，並用第三個刻度獨立檢查比例，通過才進行計算。 |
| 0:40–1:05 | 03 → 04 | 交點與查值由數學程式計算，附上像素誤差造成的範圍；支援鍵盤與繁中語音，逐字稿可以先更正再送出。 |
| 1:05–1:25 | 05 → 06 | 可以比較兩線高低、用方向鍵沿 x 軸探索，雙音提示可隨時停止。 |
| 1:25–1:45 | 08 → 07 | 刻度看不清楚時，系統拒答並轉給老師核對；人工核對的結果另外標示，不混進自動結果。 |
| 1:45–2:15 | chart-vlm-vs-graphvoice → 10 | 同一批 52 張圖，直接問 VLM 可答題較多，但 12 張不該作答的圖有 4 張仍給座標，我們是 0 張。 |
| 2:15–2:35 | chart-holdouts → 09 | 四批獨立封存都是 0 錯答；真實課本圖目前仍需要老師核對，是下一步。 |
| 2:35–2:45 | 01 | 結尾：讓圖表說得清楚，也知道什麼時候不該亂說。 |

## 不可以說的話

- 不要說「比 ChatGPT 更準」：在乾淨的合成圖上，直接問 VLM 的可答題答對數更高。
- 不要說「能讀任何課本圖」：符合範圍的真實教科書圖目前 0/6 自動作答。
- 不要說已經有視障學生或老師實際使用過，目前還沒有真人試用。
- 不要把 `audio/` 的提問聲音說成學生或視障使用者本人的聲音；片尾要註明是合成語音。

## 來源與授權

- `09-真實課本圖轉教師核對.png` 中的座標圖：Dimitrios Vrettos，*Matematica C3 Algebra 1*，「Algebra1 stm fig005 car.svg」，[CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)，取自 [Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Algebra1_stm_fig005_car.svg)。影片中出現時請在畫面或片尾標示。
- 其餘畫面中的座標圖是本專案程式繪製。兩張統計圖由 `backend/scripts/video_charts.py`（Matplotlib，配色與網站一致）產生，字型為 macOS 隨附的 Arial Unicode；重新產生：`cd backend && .venv/bin/python -m scripts.video_charts`。
- 影片須依競賽規則揭露生成式 AI 的使用方式（見 [學生學習、貢獻與競賽誠信](../../student-learning-and-integrity.md)）。
