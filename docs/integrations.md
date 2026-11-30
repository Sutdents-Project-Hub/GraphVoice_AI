# 外部整合與 AI

## 適用原因

本專案 concerns：ai, external-api, uploads, personal-data。

## 必須確認

- API、模型或服務的官方來源、授權、成本、rate limit、timeout、錯誤與替代流程。
- Key 與敏感請求由可信任環境管理；不得將 production secret 放入 App 或公開 Web。
- AI 功能需記錄模型用途、輸入資料、限制、錯誤可能性、人工覆核與競賽揭露方式。
- 外部服務失效、回傳不完整或不可用時，demo 與主要流程應有可理解的降級行為。

## 具體選型及來源
詳細候選模型、OCR、ASR、TTS、prompt、API 介面、訓練條件與成本見 [ai-models-and-training.md](ai-models-and-training.md)。實際使用的 Tesseract、OpenCV、NumPy 和語音元件見下節。OpenAI 為可選候選，API live 驗證及主辦確認待完成。每個元件建立來源紀錄：name、version/model_id、publisher/ownership、official URL、license/terms、purpose、endpoint、data transfer、cost、verified_at、competition decision、AI assistance/verification。Key 只在 backend 的本機 .env；前端不持有。使用者未授權購買 API/服務或輸入未取得的 API key。缺服務使用明標替代與 NOT_RUN。

## 本機已使用與外部候選

Tesseract 5.5.2/`eng`、OpenCV 5.1.0.95、NumPy 2.5.5、whisper.cpp 1.9.1/OpenAI 多語 base 與 macOS Meijia 已在本機執行。圖像與音訊預設留在本機。實際來源、用途與模型雜湊見 [模型及訓練](ai-models-and-training.md)。OpenAI API 介接在有 key、正數請求上限與明確授權時才可開啟。來源已依公開官方文件核對，主辦對個別來源的認可仍由學校確認。

研究對照另使用 Codex CLI 0.172.0（OpenAI，美國）透過使用者的 ChatGPT 訂閱呼叫 `gpt-6.2-sol`。輸入只有程式自製的合成圖與題目，不含個資或受限教材，沒有使用 API key，美元成本未量測。容器映像使用 Docker 官方 `python:3.13-slim`、`node:24-slim` 與 Debian 套件 `tesseract-ocr`／`tesseract-ocr-eng`（容器內為 Tesseract 5.5.0，與本機 5.5.2 不同版本）。
