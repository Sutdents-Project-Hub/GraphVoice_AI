# 觸覺圖板照片辨識原型

此原型用 A4 橫式圖板上的 ArUco 標記校準照片，辨識兩條紅、藍繩，再用老師提供的數值軸範圍建立練習。圖板的物理原點位於左上角。數值的 y 軸方向向上。版面規格見 [SHEET 與 Lesson](../../../web/lib/lesson.ts)。

## 本機介面

- Python 呼叫 `read_board(image_bytes, x_axis, y_axis)`。每軸傳入含 `min`、`max`、`tick` 的物件。成功時 `reading.lesson.model_dump(mode="json", by_alias=True)` 可直接取得前端 Lesson，含兩條線的 `from`、`to` 及交點題目。閱讀結果亦含兩線殘差與交點最大位移，單位為 mm。辨識拒答時 `reason` 與 `message` 可供 UI 顯示。無效圖片及軸資料使用輸入驗證例外。
- `spoken_summary(reading)` 供老師核對，從左往右描述兩條繩的走向，並比較共同可見範圍最左側的高低。
- 將 [board.router](../../app/board.py) 掛到 FastAPI 後，可用 `POST /v1/touch/board`。multipart 欄位為 `image`（單張 PNG／JPEG）、`x_axis` 和 `y_axis`（各自為 JSON 字串）。成功回傳 `lesson`、`residuals_mm`、`intersection_shift_mm` 和 `spoken_summary`。拒答使用 HTTP 422 與既有 `error.code`、`error.message`、`error.request_id`、`error.retryable` 格式。
- 圖片沿用 `normalize` 的 10 MiB、4096 像素長邊、1,200 萬像素與單張圖限制。路由本身限制 multipart 請求為 10 MiB + 65,536 bytes，從接收到解碼全程在記憶體處理，並限制同時處理兩個請求。現有 `app.main` 的 `RequestBoundary` 對新路徑預設 32,768 bytes。整合時須一併將此路徑加入圖片請求上限表，再以現有 App 驗證。原型已在獨立 FastAPI app 掛載驗證。

## 怎麼判斷能不能出題

從至少四個完整幾何一致的標記四角，以 RANSAC 求單應矩陣，按毫米核對重投影誤差，再將圖框拉正為每 mm 3 像素。高色度像素提供初始線方向，鄰近的較淡像素補上陰影區。沿線每 mm 取截面中位值，使粗細不均的繩子有相同取樣權重。依可見長度、缺口、殘差及斜率檢查是否適合出題。

交點要落在圖內及共同可見的 x 範圍，且距圖框超過 5 mm。對兩繩的四個端點，各沿各自繩子的法向偏移 +1.5 或 −1.5 mm，計算 16 組交點。任一組接近平行，或最大交點位移超過 12 mm，便拒答。

| 原因代碼 | 條件 |
| --- | --- |
| `MARKERS_INSUFFICIENT`、`MARKER_GEOMETRY` | 標記不足或位置校準失敗 |
| `IMAGE_MIRRORED` | 照片左右相反，例如前鏡頭鏡像 |
| `LINE_MISSING`、`LINE_SHORT` | 繩子不可辨識、缺口過大或可見線段過短 |
| `LINE_CURVED`、`LINE_VERTICAL` | 繩子偏離直線或接近垂直 |
| `INTERSECTION_UNSTABLE` | 近乎平行或端點擾動下交點不穩 |
| `INTERSECTION_OUTSIDE`、`INTERSECTION_EDGE` | 交點在圖外、超出可見線段或太靠圖框 |
| `IMAGE_DARK`、`IMAGE_BLURRY` | 圖板過暗或定位標記能辨識但邊緣太模糊 |

## 合成驗證

本次只有合成資料，沒有真實圖板照片的證據。桌面紋理、紙張、標記與繩子皆以程式繪製。照片加入透視、旋轉、拍攝距離、光線漸層、色偏、雜訊、JPEG 壓縮、輕微失焦、陰影、微彎、局部遮擋及標記遮擋。可用組每種遮擋 0–4 個標記的情形各 20 張。照片及真值只在評測程序記憶體中使用。

由 `backend/` 執行，將下列 `python` 指向專案既有虛擬環境。

```sh
python -m scripts.board_eval dev
python -m scripts.board_eval final
```

開發種子為 `20261229`，封存種子為 `20261231`。本次固定程式後，封存集只執行一次。每張可用圖須讓兩條線的四個端點都在各自真值 5 mm 內，拒答和超差都計入未通過。延遲涵蓋解碼及 `read_board`，排除產圖、multipart、網路。門檻為可用組通過率至少 90%、應拒答組零誤放及延遲中位數不超過 300 ms。完整數字及失敗樣本索引見 [封存結果](final-results.json)。

在四個標記都擠在同一側時，單應校準在遠端較易受角點誤差影響。遮住繩端時只能回報可辨識的端點。嚴重失焦讓標記完全讀不到時，可能回報標記不足。尚待實際印製、鋪繩、拍照與老師操作驗收。原型程式與合成驗證由 Codex 產出及執行。

| 封存項目 | 結果 |
| --- | --- |
| 可用照片端點誤差 | 95／100 張四端皆在 5 mm 內。另 5 張仍產生練習，但至少一端超差，最大值為 26.414 mm。 |
| 近乎平行 | 20／20 拒答，皆為 `INTERSECTION_UNSTABLE`。 |
| 交點在圖外 | 20／20 拒答，19 張為 `INTERSECTION_OUTSIDE`，1 張優先回報 `LINE_MISSING`。 |
| 少一條繩 | 20／20 拒答，皆為 `LINE_MISSING`。 |
| 標記不足 | 20／20 拒答，皆為 `MARKERS_INSUFFICIENT`。 |
| 180 張單張處理延遲 | 中位數 26.878 ms，第 95 百分位 32.949 ms，最長 42.437 ms。macOS arm64、Python 3.13.3、OpenCV 5.1.0，單程序。 |

封存之後，兩輪跨家審查（Claude、Codex）發現手指沿著紅繩壓住時，膚色會被當成繩子的延長，讓原本該拒答的照片出題。現在凡是放得進直徑 7.7 mm 圓盤的色塊，連同周圍 3 mm，一律不算繩子。測試涵蓋三種膚色、兩種粗細、兩種長度、三種位置，共 36 種組合，全部拒答。修正後開發組 72 張仍為 39／40 張端點在 5 mm 內、32 張應拒答零誤放。上表的封存結果是修正前的版本，沒有重跑。直徑超過 7.7 mm 的繩子不能用。
