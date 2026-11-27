# 系統架構與元件邊界

## 架構原則

- Repository 預設為單一 Git repository，只有根目錄可擁有 `.git/`。
- `web/`、`app/`、`cms/`、`backend/`、`worker/` 等 component 本身就是 framework root；manifest 與 lockfile 直接位於該目錄。
- 不建立 project-name 或 framework-name wrapper。跨 component 共用程式碼只有在至少兩個真實使用者存在時才放入 `packages/`。
- 未指定技術時採公司基線：Node.js 24 LTS、TypeScript、pnpm、Next.js、React Native with Expo、Payload CMS、NestJS 與 PostgreSQL。
- 學生因競賽、既有 starter、硬體、授權或團隊能力採不同技術時，以核准 Profile 記錄的選型為準。
- 本機 Docker Compose project 固定為 `graphvoice_ai`。
- 主要 Compose 檔明確設定頂層 `name: graphvoice_ai`，service 使用責任角色且原則上不設定 `container_name`。



## 已核准元件

- `web/`：Web 前端；framework=`Next.js`；package_manager=`pnpm`；technology_source=`specified`。
- `backend/`：後端／API；framework=`FastAPI`；package_manager=`pip`；technology_source=`specified`。

## 結構例外

無；使用公司固定 component root。

## 跨元件與信任邊界

- UI 可見性不是授權；秘密、資料庫、重要外部 API 與高風險操作由可信任的 backend／platform 邊界持有。
- 新增 component、改變 framework／runtime／package manager、移動責任或建立新的外部服務前，先更新本文件與 Profile 並取得批准。

## 專案限制

- 2026-12-01 23:59:59 報名截止；12/11 初賽、12/19 決賽；按真實完成狀態交件
- 本次只做 scaffold 與規格；不安裝框架、實作功能、部署或推送
- P0 每軸至少三個可讀刻度、兩條不同色連續非垂直直線、線性數值軸
- Python AI/CV/數值運算採 FastAPI，避免跨語言搬移算法；前端採公司 Next.js 基準
- AI 訓練與推論不得使用中國或中資來源模型或介接工具；逐項核對來源
- 自動與教師模式分開，禁止測試真值洩漏、硬編答案或捏造實驗；揭露 AI 與指導者貢獻
- 不蒐集真實學生個資或上傳敏感教材；第三方 API 需核對條款、來源與費用
