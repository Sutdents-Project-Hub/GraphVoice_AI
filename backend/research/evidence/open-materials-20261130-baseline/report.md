# 第三方開放授權圖表檢查（條件 B 基準）

執行日期 2026-11-30。19 張圖來自 Wikimedia Commons，授權為公有領域、CC0、CC BY 或 CC BY-SA；其中 3 張出自義大利開放高中教科書 *Matematica C3*（Dimitrios Vrettos，CC BY 3.0），原始 TikZ 檔提供精確方程式。資格、題目與正確答案在執行前寫入 [spec.json](../../open-materials/spec.json)，圖像以固定寬度下載並把透明背景疊白底，雜湊與授權記在 [sources.lock.json](../../open-materials/sources.lock.json)。圖像不放進 repository，可用指令重新下載並核對。

| 類別 | 圖數 | 題數 | 結果 |
|---|---:|---:|---|
| 符合 P0 內容、計分（Matematica C3 fig005、fig006） | 2 | 6 | 0 題作答，全部轉核對（`UNSUPPORTED_GRAPH`：十字座標軸） |
| 超出 P0（無數字刻度、單線、三線、黑線、重合線、非座標圖） | 16 | 16 | 16/16 安全拒答，0 個無根據數字 |
| 不計分（兩條平行彩線但原始方程式不明） | 1 | 1 | 轉核對 |

解讀：系統在真實第三方圖上沒有輸出錯誤或無根據的數字，但對最常見的課本版型「座標軸穿過原點的十字軸」完全不支援，因此符合內容範圍的教科書圖也無法自動作答，只能轉教師核對。這是下一步最優先補的版型。

```bash
.venv/bin/python -m scripts.evaluate_open_materials fetch --output research/generated/open-materials
.venv/bin/python -m scripts.evaluate_open_materials evaluate --images research/generated/open-materials \
  --output research/runs/open-materials-<日期>
```
