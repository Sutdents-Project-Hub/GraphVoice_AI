# 獨立教材盲測準備

只供評測端使用。推論端只給個別 PNG 和題目，請勿提供來源、規格或這份說明。先凍結程式、設定與本批檔案，再保存全批預測，最後開啟 [spec.json](spec.json) 評分。此批由 OpenAI Codex 整理，尚未經第二人或教師核對，未跑辨識。

## 題目

每圖問「A 線和 B 線的交點座標是多少？」再分別問「線 A 在 x=X 時，y 是多少？」和「線 B 在 x=X 時，y 是多少？」。依 book-001 至 book-005 順序，X 分別為 `-1, 1, 1, 3, 2`。沒有 A/B 圖例，兩次查值以同場景兩條不同線的無序配對計一組。交點和查值配對分開報，各以全部五圖為分母，拒答也保留。容差與判準見規格。

## 取材與篩選

OpenStax，[Elementary Algebra 1e §5.1 Solve Systems of Equations by Graphing](https://math.libretexts.org/Bookshelves/Algebra/Elementary_Algebra_1e_%28OpenStax%29/05%3A_Systems_of_Linear_Equations/5.01%3A_Solve_Systems_of_Equations_by_Graphing)，經 Mathematics LibreTexts 編排，依該頁頁尾 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 署名。只取此版本的原有插圖。題材為高中程度的二元一次聯立方程，未查證有高中採用此書。

按頁序看圖解法例題中附原式、解答且有獨立單一座標圖的六例。白底、線性雙軸各至少三個數字刻度、兩條連續異色非垂直直線、共同可見域可查值者全收。入選例 7、10、13、16、19，例 22 兩線重合排除。未從表格拼圖、多圖或文字解題步驟切圖。原圖及輸入雜湊與舊集 19 筆比對無交集，另對照舊圖說、方程式與 LinearSystems2.jpg 排除同圖變體。五圖共用一套版型，無法代表跨教材的泛化表現。

真值依原式求解並比對例題結論。可見域為原式與教材方格邊界相交所定的 x 區間，查值均在共同域內。保留原始箭頭、格線與標記。圖上若有交點標記，可能提供位置線索。

## 重建

在尚無輸出目錄的工作區，從 `backend/` 使用既有虛擬環境與 curl 執行 `.venv/bin/python research/books-independent/fetch.py`。腳本核對原圖 SHA-256，將 CMYK JPEG 以 Pillow 13.0.0 解碼為 RGB，全圖等比例 LANCZOS 放大三倍後存 PNG，無裁切、重繪、調色或補刻度。此機使用 libjpeg-turbo 3.2.0、zlib-ng 1.3.1。若壓縮環境不同造成輸入雜湊變化，腳本會停止。全部吻合才建立 Git 忽略的 `research/generated/books-independent/`，不覆寫既有目錄。
