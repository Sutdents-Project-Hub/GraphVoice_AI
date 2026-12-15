# 決賽追加教材盲測準備

本目錄只供評測端使用。先凍結版本、設定、題目、圖片和本批檔案，推論端只給各 PNG 與題目。圖號與舊批重複，按目錄隔離。全批預測存妥後才讀 [spec.json](spec.json) 評分。OpenAI Codex 負責取材與算術核對，未跑辨識，待第二人或教師複核。

## 題目與計分

依 book-001、book-002 順序，X 為 `-1, 1`。每圖在同一場景依序問「A 線和 B 線的交點座標是多少？」、「線 A 在 x=X 時，y 是多少？」、「線 B 在 x=X 時，y 是多少？」。原圖無 A/B 對照，查值須為相異兩線，按 y 排序逐一核對，兩筆皆對才計一組。沿用 [score_books.py](../score_books.py)，交點判斷、查值配對各以全兩圖為分母，保留拒答。每軸容差均為主刻度間距的十分之一，即 0.1。

## 來源與界線

以下兩圖均由 OpenStax 提供，經 Mathematics LibreTexts 編排，依各頁頁尾標示採 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)。2026-12-15 取得，圖號依網頁。再散布請保留署名、教材與授權連結和下方轉檔說明。

- [College Algebra 1e §2.3，圖 5](https://math.libretexts.org/Bookshelves/Algebra/College_Algebra_1e_%28OpenStax%29/02%3A_Equations_and_Inequalities/2.03%3A_Linear_Equations_in_One_Variable)。採圖內印刷方程式，核對正文所述斜率與替代文字的式子。替代文字的縱軸範圍與圖面不符，以圖上數字為準。教材未另列交點解答。
- [Precalculus 1e §2.2，例 12 圖 25](https://math.libretexts.org/Bookshelves/Precalculus/Precalculus_1e_%28OpenStax%29/02%3A_Linear_Functions/2.02%3A_Graphs_of_Linear_Functions#Solving_a_System_of_Linear_Equations_Using_a_Graph)。圖說及替代文字有符號誤植，取題幹原式，與逐步解答、線的方向、截距及圖中標記交叉核對。橫軸 t 對應查詢 x。

同一批按上述頁序檢查平行、垂直與聯立圖解段落的圖 4–8 和圖 20–25。要求白底單圖、兩條異色連續非垂直直線、線性雙軸各至少三個數字刻度、主刻度間距均為 1、原式可核對且有共同可見區段。排除多線圖 4、22，刻度數字不足的圖 6、7，主刻度間距為 2 的圖 8、23，以及缺相符原式的圖 20、21。圖 24 與先選的圖 5 同斜率組合，排除平移變體。核對前三批 books 的來源、原圖與輸入雜湊、斜率組合，以及 open-materials 的圖說、可用雜湊與已知斜率。缺原式的舊圖無法逐式比對。

真值由兩式聯立及代入求得，按方格邊界與原式求可見域。保留原圖文字與標記，可能提供解題線索。兩圖同一出版者，與既有圖風格相近，不能代表一般教材或學生使用成效。

## 重建

在尚無輸出目錄的工作區，從 backend/ 執行 `.venv/bin/python research/books-final/fetch.py`。沿用 books-external 腳本，以 curl 取得 revision=1 原檔並核對 SHA-256。Pillow 13.0.0 將 RGB JPEG 整圖等比例 LANCZOS 放大三倍，存 RGB PNG（compress_level=6），無裁切、換色或重繪。本機為 libjpeg-turbo 3.2.0、zlib-ng 相容版本 1.3.1。全部輸入雜湊吻合才建立 Git 忽略的 `research/generated/books-final/`，不覆寫既有目錄。
