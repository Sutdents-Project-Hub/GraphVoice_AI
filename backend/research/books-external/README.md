# GraphVoice 2.6 外部教材盲測準備

本目錄只供評測端使用。先凍結程式、設定與本批檔案。推論端只給個別 PNG 和題目，勿提供本說明、來源或規格。圖號與前批共用，請依批次目錄區隔。全批預測保存後才開啟 [spec.json](spec.json) 評分。OpenAI Codex 負責取材、標註及算術核對，未跑辨識，尚待第二人或教師核對。

## 題目與計分

依 book-001 至 book-005 順序，X 為 `4, -3, -1, 1, -4`。每圖先問「A 線和 B 線的交點座標是多少？」再分別問「線 A 在 x=X 時，y 是多少？」與「線 B 在 x=X 時，y 是多少？」。原圖無 A/B 圖例，查值須來自同一場景的兩條不同線，指定 x 相同，兩個 y 排序後逐一核對，皆合格才算一組正確。交點和查值配對分開報，各以全部五圖為分母，保留拒答。各軸容差沿用主刻度的 0.1 倍，本批皆為 0.1。

## 來源與篩選

OpenStax，[Algebra and Trigonometry 1e §11.1 Systems of Linear Equations - Two Variables](https://math.libretexts.org/Bookshelves/Algebra/Algebra_and_Trigonometry_1e_%28OpenStax%29/11%3A_Systems_of_Equations_and_Inequalities/11.01%3A_Systems_of_Linear_Equations_-_Two_Variables)，經 Mathematics LibreTexts 編排，按該頁頁尾 [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 署名。使用頁內圖號，部分原檔名含 Precalc 及不同章圖號。原頁最後編輯日期為 2024-12-26，取圖日期為 2026-12-13。

推論前按頁序檢查聯立方程例題及練習的圖 3 至 10，排除開場插圖、系統類型比較拼圖及後段商業應用。要求單一白底線性座標圖、每軸至少三個可讀數字刻度、兩條異色連續非垂直直線、原式及獨立文字解答可查，查值點在共同可見域內。為沿用 books-transfer 的固定容差，僅收兩軸主刻度間距均為 1 的圖。排除與舊集或本批同圖、同題或斜率組合相同的平移變體。

圖 4 的 y 軸及圖 9 的兩軸主刻度間距為 2，圖 10 兩線重合。其餘圖 3、5、6、7、8 全收。已比對 books-independent、books-transfer 及 open-materials 三批的來源、雜湊、已知方程式與圖說。舊集未提供原式者只能依圖說與圖檔資訊排除重複。另查 OpenStax Intermediate Algebra 1e §4.2、§4.2E 和第 4 章複習，遇到重複題、步驟拼圖、缺獨立圖或同色線，未採用。

依題目原式求解並核對教材文字解答。圖 5 按方格邊界取可見域，其餘按箭頭尖端對應的外側刻度與原式求 x 區間，忽略像素取整誤差。保留箭頭、方程式與交點標記，圖上文字可能直接提供解題線索。五圖同出一頁，只能作單一教材版型的工程測試，未確認高中採用此書。

## 重建

從 backend/ 在尚無輸出目錄的工作區執行 `.venv/bin/python research/books-external/fetch.py`。沿用 books-transfer 的腳本與 curl，下載 revision=1 原圖並核對 SHA-256。Pillow 13.0.0 解碼 RGB JPEG，整圖以 LANCZOS 等比例放大三倍，存成 RGB PNG（compress_level=6）。未裁切、重繪、換色或補字。此機使用 libjpeg-turbo 3.2.0、zlib-ng 2.3.3（zlib 相容版本 1.3.1）。全部輸入雜湊相符才建立 Git 忽略的 `research/generated/books-external/`，不覆寫既有目錄。
