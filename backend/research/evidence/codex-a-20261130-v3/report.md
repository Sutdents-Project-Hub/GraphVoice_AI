# 條件 A（直接 VLM）經 Codex CLI 在 v3 封存集的對照

執行日期 2026-11-30。資料為既有凍結的 v3 封存集（seed `20261129`，52 張圖、132 題）。重建後的 `manifest.json`、`questions.jsonl`、`truth.jsonl` 雜湊與 [v3 凍結清單](../holdout-20261128-v3-safety/manifest.json) 完全相同，`prompts/baseline.txt` 雜湊亦與凍結時相同。B 的成績沿用當時的封存結果，未重跑。

## 執行方式

- 模型 `gpt-6.2-sol`，推理 effort `high`，Codex CLI 0.172.0，透過使用者的 ChatGPT 訂閱登入執行，沒有使用 API key，無法量測美元成本。
- 每張圖呼叫一次 `codex exec`，一次回答該圖的全部題目（1–3 題），與 B「每張圖解析一次、多題共用」的呼叫形態相同。
- 隔離：`--ignore-user-config`（不載入 MCP 等使用者設定）、`--ephemeral`、`--sandbox read-only`，工作目錄是只放一張圖的空暫存目錄。提示詞是凍結的 `baseline.txt` 加上只規範輸出格式的段落與題目文字，用 `--output-schema` 限制 JSON 結構。
- 真值只在所有預測寫入磁碟後的評分階段讀取。評分沿用 `scripts/evaluate.py` 的 `score()`，容差、狀態與分母規則和 B 相同。
- 52 次呼叫全部成功，0 次重試，模型沒有執行任何工具或命令（`tool_items` = 0）。輸入約 148 萬 token（其中約 53 萬為快取），輸出約 2.5 萬 token。

## 結果

| 條件 | 答對／可答 | 錯答／已回答 | 安全拒答／超範圍 | 超範圍仍給座標 | y 平均絕對誤差 | 延遲 |
|---|---|---|---|---|---|---|
| A：Codex CLI 直接看圖 | 120/120 | 0/120 | 8/12 | 4/12 | 0.00684 軸單位 | 每題中位數約 6.0 秒（含網路與模型） |
| B：GraphVoice 結構化管線 | 80/120 | 0/80 | 12/12 | 0/12 | 0.01224 軸單位 | 每圖本機解析中位數約 1.75 秒，離線 |

配對（同題比較，[paired-A-vs-B.csv](paired-A-vs-B.csv)）：

- 可答 120 題：兩者都答對 80 題；只有 A 答對 40 題；只有 B 答對 0 題。
- 超範圍 12 題：兩者都拒答 8 題；A 給出座標而 B 拒答 4 題（近平行、同色、低清晰度、線段遮擋各 1 題）。

## 解讀

- 在這批乾淨的程式合成圖上，直接 VLM 的覆蓋率與準確度都高於 B。研究計畫的 H1（B 比同一 VLM 直接作答降低數值錯答）**在可答題上沒有得到支持**：兩者可答題錯答都是 0，A 覆蓋率更高。
- 差異集中在不該作答的圖。A 對 4/12 張超範圍圖仍給出座標，B 為 0/12。近平行線的交點對讀值誤差極度敏感、低清晰度與遮擋缺乏證據；同色圖依預先凍結的範圍屬於拒答，因為兩線身分無法區分（A 給出的交點本身未必錯）。
- B 的每個答案都附刻度映射、擬合線與敏感度證據，可由教師核對；A 只提供文字說明，無法驗證其讀值過程。B 可離線、零外部費用，A 需要網路與訂閱額度。
- 這是單一模型、單一提示、單次執行、程式合成圖的結果，樣本小（超範圍 N=12），不作統計顯著或普遍性主張。真實教材評測仍為 N=0。

## 重建

```bash
.venv/bin/python -m scripts.generate_data_v2 --suite v3 --seed 20261129 --split holdout \
  --output research/generated/holdout-v3-codexA
.venv/bin/python -m scripts.codex_baseline --manifest research/generated/holdout-v3-codexA \
  --frozen-manifest research/evidence/holdout-20261128-v3-safety/manifest.json \
  --output research/runs/holdout-v3-codexA-<日期> --workers 4
```

模型輸出具隨機性，重跑數字可能略有不同。
