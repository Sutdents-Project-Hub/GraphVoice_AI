# 作品影片製作檔

2 分 50 秒、1920 × 1080、30 fps，無旁白，使用背景音樂、點擊與打字音效、綜藝式字幕。已上傳 [YouTube](https://youtu.be/EqlB6Ml-b4g)，縮圖為 `docs/delivery/youtube-thumbnail.png`。成片輸出在 `film/renders/`，不推上 GitHub。

| 時間 | 段落 | 內容 |
|---|---|---|
| 0:00–0:15 | 片頭 | 作品名稱、隊伍「聲而有數」、競賽名稱，兩條直線畫出交點 |
| 0:15–0:40 | 創作動機 | 螢幕閱讀器只念出「圖片」；W3C WCAG 1.1.1 要求文字替代；直接問 VLM 不該答的 12 張圖仍有 4 張給座標 |
| 0:40–1:05 | 核心技術 | 讀刻度 → 第三刻度驗算 → 擬合直線 → 數學程式算交點 → 誤差範圍；任一步不通過就不回答 |
| 1:05–2:05 | 實際操作 | 真實工作台錄影：語音問交點、打字問負小數、語音追問「另一條呢」、方向鍵沿 x 軸探索、刻度不足時拒答並轉教師核對 |
| 2:05–2:35 | 研究數據 | VLM 對照、四批封存錯答 0、消融實驗 |
| 2:35–2:50 | 結論 | 作品價值與片尾 |

所有數字取自 [研究評測](../docs/research-evaluation.md)。

## 實際操作段落怎麼錄的

`capture/record.mjs` 用 Playwright 操作本機正式版工作台（web 3215、backend 8100，backend 需有本機 Whisper）：

- 3200 × 1800 視窗、頁面 zoom 2，版面等同 1600 × 900，畫面為 2 倍解析度，剪輯時放大仍清楚。
- 頁面上加了看得見的游標與點擊漣漪；麥克風輸入改為播放 `docs/delivery/video-kit/audio/` 的模擬使用者音檔，之後的錄音、本機 Whisper 轉寫、提問、計算都走真實系統。這次兩句都轉寫正確（「兩條線在哪裡相交?」「另一條呢。」）。
- 朗讀答案時，瀏覽器在無頭模式下不會錄到聲音，所以剪輯時在按下「朗讀答案」的時間點放入同一句答案的系統語音檔。
- 每個點擊、打字、語音的時間與座標寫進 `capture/events.json`，剪輯時用來做鏡頭跟隨、圈選、音效與字幕。

## 重新產生

```bash
# 1. 啟動 backend（8100）與 web 正式版（3215）後錄製並轉檔
node video/capture/record.mjs
python3 video/capture/encode.py
cp video/capture/out/operation.mp4 video/film/assets/video/
node video/capture/stills.mjs          # W3C 規範頁截圖
# 2. 配樂與音效（NumPy 合成，原創）、組合場景
backend/.venv/bin/python video/tools/make_audio.py
python3 video/tools/build.py
# 3. 檢查與輸出（HyperFrames）
cd video/film
npx hyperframes check
npx hyperframes render -q delivery -o renders/raw.mp4
# 4. 音量正規化到 YouTube 建議的 -14 LUFS
ffmpeg -i renders/raw.mp4 -c:v copy -af loudnorm=I=-14:TP=-1.5:LRA=11 -ar 48000 -c:a aac -b:a 192k renders/GraphVoice-作品影片.mp4
```

剪輯點、鏡頭、圈選與字幕都在 `tools/plan.py`；片頭、動機、技術、數據、結尾的版面在 `tools/scenes/`。不要直接改 `film/compositions/`，它們由 `build.py` 產生。

## 檢查結果（2026-12-01）

- `hyperframes check`：0 錯誤。保留的警告：中文字型使用本機蘋方（只能在 Mac 上輸出）；兩處字幕的對比檢查量不到白字外框，實際畫面以深色描邊維持可讀；「實際操作」開場字卡停留 1.8 秒，略低於建議的 1.95 秒。
- 成片：170.1 秒、1920 × 1080、30 fps、H.264 + AAC，整體響度 -14.5 LUFS、峰值 -1.6 dBFS。說話時配樂自動壓低。
- 配樂每個段落交界前一小節有過門與漸強，進入新段落時有輕重拍；結尾在 2:45 落下收尾和弦，到 2:50 自然衰減（約 -41 dB），不是淡出。
- 轉場：段落之間在同一張方格紙底上模糊交替；實際操作段落內每個剪接點有 0.35 秒模糊轉場，結束時淡出到數據頁。
- 聲音是量測的，沒有人實際聽過；畫面逐段抽格檢查過。

## 素材與授權

- 配樂與音效：`tools/make_audio.py` 以程式合成，本作品原創。
- 示範語音：macOS 系統語音美佳合成，片尾已註明。
- W3C 規範頁截圖：W3C Web Accessibility Initiative，Understanding SC 1.1.1 Non-text Content，畫面上標示來源。截圖不提交，用 `stills.mjs` 重新擷取。
- 字型：介面中文用 macOS 隨附的蘋方（本機輸出），英文與數字用 HyperFrames 內建的 Inter 與 JetBrains Mono。
