# 學生專案 Profile

## 基本資訊

- Project name：GraphVoice_AI｜視障學生數理圖表語音助手
- Repository name：`GraphVoice_AI`
- Project slug：`graphvoice-ai`
- Local Docker Compose project：`graphvoice_ai`
- Stage：`competition`
- Product type：`web`
- 初始 Bootstrap mode：`scaffold`。目前已建立 Next.js 與 FastAPI 本機執行版本。
- Deployment：`unconfirmed`
- Team collaboration：`true`
- Technology policy：未指定時採公司技術基線
- Structure exception：無；使用固定 component root

## 摘要

以清晰高中數學二維座標圖為輸入，透過圖像證據、獨立刻度校驗、確定性數值運算與繁中語音問答，支援非視覺自主查圖；以封存資料比較直接 VLM 與結構化管線。

## 元件

- `web`：path=`web`，kind=`web`，framework=`Next.js`，package_manager=`pnpm`，quality=lint, typecheck, test, build，technology_source=`specified`
- `backend`：path=`backend`，kind=`backend`，framework=`FastAPI`，package_manager=`pip`，quality=lint, typecheck, test，technology_source=`specified`

## 功能領域

- 清晰雙彩色非垂直直線圖的自動解析、三刻度驗證與證據視覺化
- 可見範圍內交點、指定 x 查 y、圖形概述與拒答
- 繁中語音及鍵盤查詢、可停止的雙音走勢與朗讀、教師核對模式、離線直線圖練習
- 程式生成精確真值、基線與消融、非視覺工程驗收
- AI 自動化實作與可追溯學生學習、競賽文件及展示

## 專案限制

- 2026-12-01 23:59:59 報名截止；12/11 初賽、12/19 決賽；按真實完成狀態交件
- 本機 P0 依實際驗收記錄，部署與發布另行授權。
- P0 每軸至少三個可讀刻度、兩條不同色連續非垂直直線、線性數值軸
- Python AI/CV/數值運算採 FastAPI，避免跨語言搬移算法；前端採公司 Next.js 基準
- AI 訓練與推論不得使用中國或中資來源模型或介接工具；逐項核對來源
- 自動與教師模式分開，禁止測試真值洩漏、硬編答案或捏造實驗；揭露 AI 與指導者貢獻
- 不蒐集真實學生個資或上傳敏感教材；第三方 API 需核對條款、來源與費用

## 關注事項

- ai
- external-api
- uploads
- personal-data

## 假設

- 前端 Next.js/TypeScript/pnpm；Python 3.13 與 FastAPI/pip 已以本機 3.13 執行並固定依賴；初始計畫預定 3.12
- 本地單機演示優先，無 DB、登入、CMS 或 worker 需求；另提供可選的本機 Docker Compose 啟動（非部署）
- 預訓練合規 VLM/OCR/ASR/TTS 加 CV 與確定性運算優先；不預設須自訓
- 隊伍人數依正式報名確認；四角色是工作分組，不假設恰好四人

## 未決定事項

- 參賽者及學校指導老師資格、AI/外部指導者的實際貢獻可否符合主辦要求
- 高中職統一評選專用細項及配分未公開確認
- 實際模型 ID、API 金鑰、授權及支出需確認；不預先開通或消費
- Windows Chrome NVDA 是否可取得；Mac VoiceOver 作工程補充
- 沿用既有 GitHub 遠端 Sutdents-Project-Hub/GraphVoice_AI。公開授權條款及部署平台尚未決定
