# 第二批獨立教材盲測準備

此目錄只供評測端使用。先凍結程式、設定與本批檔案。推論端只提供個別 PNG 和題目，勿提供規格、來源或本說明。與第一批共用圖號，請用批次目錄區分。全批預測保存後才讀 [spec.json](spec.json) 評分。OpenAI Codex 只做取材與標註，未跑辨識，待第二人或教師核對。

## 盲測題目

每圖先問「A 線和 B 線的交點座標是多少？」再分別問「線 A 在 x=X 時，y 是多少？」和「線 B 在 x=X 時，y 是多少？」。依 book-001 至 book-003 順序，X 分別為 `1, -1, 1`。無 A/B 圖例，同場景不同線的兩筆查值合為一組無序配對。交點與查值配對各以全三圖為分母，保留拒答。各軸容差沿用主刻度的 0.1 倍。

## 來源與選取

OpenStax，[Elementary Algebra 1e §5.1E Exercises](https://math.libretexts.org/Bookshelves/Algebra/Elementary_Algebra_1e_%28OpenStax%29/05%3A_Systems_of_Linear_Equations/5.01%3A_Solve_Systems_of_Equations_by_Graphing/5.1E%3A_Exercises)，經 Mathematics LibreTexts 編排，依此頁頁尾 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 署名。這是同書另一習題頁，圖號採頁面 Exercise 編號，原檔名的數字可能不同。屬高中程度的二元一次聯立方程，未確認高中採用此書。

按頁序檢查八道附圖解答，要求單一白底線性圖框、兩軸各至少三個數字刻度、兩條異色連續非垂直直線、原式及獨立解答可查。排除第 35、37 題的垂直線、第 45 題的重合線，以及第 31、41 題與前批同斜率組合的平移變體。全收其餘第 9、11、39 題。比對前五圖及舊 19 圖的來源與雜湊，核對已知方程式及舊集圖說。未依辨識結果挑圖。

真值取自題目原式並核對解答。可見域按原式與方格邊界求得，查值點在共同域內。原圖保留方程式標籤、箭頭及標記，可能提供解題線索。三圖來自同一教材頁，僅能檢查這一版型。

## 重建

在沒有輸出目錄的工作區，從 `backend/` 執行 `.venv/bin/python research/books-transfer/fetch.py`。沿用第一批的腳本與 curl，先核對原檔 SHA-256。原 PNG 的 alpha 全為 255，Pillow 13.0.0 解碼為 RGB 後整張等比例 LANCZOS 放大三倍，存成 PNG，未裁切、調色、補刻度或重繪。此機使用 zlib-ng 1.3.1。全部輸入雜湊吻合才建立 Git 忽略的 `research/generated/books-transfer/`，不覆寫既有目錄。
