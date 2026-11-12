# 可直接交給 coding agent 的實作 prompt

以下內容可整份貼入本專案的 coding agent。所引用文件均在同一 repo；研究 raw/cache 與稽核 JSON 是本機研究產物，不要求它們存在於每個新 checkout。

---

請在 `etl_taiwan_disaster_closure` 完整實作「人事行政總處天然災害停班停課資料擷取與解析」。先讀取本 repo 的 [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md) 與[來源解析報告](reports/停班停課來源解析.md)，並遵守使用者及上層工作區指示。此新 repo 是本次明確授權範圍；不讀寫其他專案。

## 實際使用方式

程式在 **Windows 本機**執行，HTTP 擷取完成後將 JSON 快照與 CSV 寫入：

```text
V:\Rserver\Disease_modle_data\disaster_closures
```

server 只從下列對應位置讀取已完成的檔案：

```text
/media/sf_Eic02/Disease_modle_data/disaster_closures
```

第一版必須同時支援官方全部歷史公告回補、即時單次擷取、前景持續輪詢與離線重新解析，並提供下列乾淨資料的可選 PostgreSQL 發布功能。不要停在架構建議或 scaffold；請完成可執行的 CLI、來源處理、解析、錯誤狀態及檔案發布程式碼。使用小量清楚的 Python 模組，避免通用框架、未使用的 API 介面或額外資料庫。

## 必須實作的入口與輸出

歷史入口：`https://www.dgpa.gov.tw/informationlist?uid=374`。即時入口：`https://www.dgpa.gov.tw/typh/daily/nds.html`。以中文官方內容為準。NCDR 舊 RSS 回應 HTTP 200 仍可能要求會員登入，不能視為空資料；第一版不依賴尚未取得授權的 CAP/API。

依指南固定 `main.py history --all`、`main.py live --once`、`main.py live --interval-seconds 300`、`main.py reparse --input-dir ...` 與 `--output-dir`。命令支援 timeout、有限重試退避及清楚非零退出；不自動建立 Windows 排程。輪詢只用單一 writer、Ctrl+C 正常結束。預設共享路徑不可寫時明確失敗，不靜默改存別處。

輸出契約完整依照指南：原始 bytes／HTTP metadata、每次不可變 run 的 snapshot.json 與 UTF-8 BOM records.csv、歷史 inventory/coverage 帳本，最後替換單一 latest_manifest.json。manifest 同時描述本次 attempt 與 last_success；失敗／部分解析不能刷新舊成功時間或發布空正常資料。JSON/CSV 使用相同 snapshot_id，檔案完成後才發布指向它們的 manifest。不要把兩次 latest 檔覆寫誤稱跨檔交易。歷史／即時擷取與 reparse 預設只產生檔案，PostgreSQL 寫入必須由獨立明確的發布指令觸發；不使用 SSH/server，不改其他專案或既有模型欄位。

## PostgreSQL 正式表保持乾淨

使用者已確認 PostgreSQL 正式資料表 `disaster_closure` 僅保留以下 **11 欄**，不得把研究、解析或執行 metadata 混入此表：

| 欄位 | 用途 |
|---|---|
| date | 公告實際適用日期，對應解析結果 effective_date |
| city | 縣市，保留當時行政區語意，僅整理字形 |
| scope_type | 全縣市／鄉鎮／村里／學校／機關 |
| scope_name | 局部適用範圍；全縣市時為 NULL |
| school_scope | 學制限制，例如國中以下；無限制時為 NULL |
| work_status | 停班／照常／未宣布／未知 |
| school_status | 停課／照常／部分停課／未宣布／未知 |
| period | 全天／上午／下午／晚上／指定時段，保留 from/until/range 差異 |
| start_time | 來源明示的開始時間；未指定為 NULL |
| end_time | 來源明示的結束時間；未指定為 NULL |
| first_seen_at | 本系統首次取得此版本的帶時區時間；歷史回補為 NULL |

正式表不加入原始 HTML、公告原文、來源 URL、HTTP headers、hash、snapshot ID、parser 版本、解析狀態／錯誤或執行日誌；這些維持存在 JSON／研究與診斷檔案。檔案版 records.csv 的追溯欄位照原契約保留，PostgreSQL 發布時明確投影上述 11 欄，不能整份 DataFrame 直接寫入。

只發布解析完成、適用日期與地區範圍明確的紀錄。unparsed、conflict、無法判定的地區／時段留在檔案及排除清單；已正確辨識的 unannounced/unknown 狀態保留原義，不當作 parser 成功判定的替代品。「無訊息」不產生資料列，不補全縣市 normal/0；局部或半日規則保留實際範圍與時段，不擴張為全縣市／全天。相同資料重跑應去重；矛盾版本不能任意覆寫，空輸出或失敗不得刪除既有公告。

PostgreSQL 連線與目標 schema 由環境／明確設定提供，不硬編碼憑證、不猜測現有正式 schema。預設擷取不寫庫，發布功能與檔案擷取分開；這次 coding task 僅實作並靜態核對發布程式，不實際連線或上傳資料庫。

## 歷史完整性與解析要求

動態探索所有清單頁與 PID，下載每份詳頁與全部中文附件；無附件時處理正文。保存 URL、PID、附件身分、內容 hash、原始 bytes、解碼方式與抓取時間，支援斷點重抓及重新解析。清單數、下載數、來源格式辨識、原文片段覆蓋與正式解析紀錄數分開統計。不得寫死目前 503 筆／51 頁。

研究已確認三類中文附件格式（新版 `table#Table`、舊 UTF-8 table、Big5 table）與正文型公告。DOM 必須依表頭／合併格定位縣市和情形，排除 table 內的法規備註。保留 `<br>`／段落邏輯邊界，折疊 HTML 原始縮排換行，再處理同格多日期、多時段、多範圍。不得將研究 7,910 個粗分 text-line 片段直接當正式事件或解析驗收分母。

以下是真實官方反例，具體 URL 與口徑見來源報告；靜態對照時必須逐項涵蓋：

- PID 10246：同一公告兩份中文附件，不能任選第一份或靠後綴猜版本。
- PID 6960：舊三欄 table 與 rowspan，不能固定取每列前兩欄。
- PID 12687：同格今天與明天，適用日以來源頁／事件日為基準，不以抓取日或上架日推算。
- PID 11485：照常上班、停止上課，work/school 分欄。
- PID 10763／7025／7111：時刻「前」、下午及晚上、上午與下午不同狀態。
- PID 7061／7132：全縣市預設加局部例外、學校／機關清單、今日及 8時40分；不能把局部規則擴張成全縣市。
- PID 7066：無附件正文型；不能當空公告。
- PID 12744：尚未宣布／未列警戒，不等於正常。
- PID 10640：歷史上架日與事件日相差多日，不能代替事件日或首次公布時間。

「已達／未達標準」「停止／照常」「辦公／上班」、部分學制、當時縣市名稱等，只有語法與上下文明確時才正規化；原文及定位始終保留。用明確狀態表達 stop、normal、partial、unannounced、unknown；不以 0 補未知。遇到無法唯一拆解的片段，輸出 unparsed/conflict、原文與原因，保留帳本，不靜默跳過，也不用 LLM 猜測正式模型特徵。

## 時間與模型可用性

依指南分開 `effective_date`、`fetched_at`、`source_updated_at`、`archive_published_at`、live `first_seen_at`。全部完整時間戳帶 `+08:00`。來源更新標記與歷史上架日都不是保證的首次公布時間。

歷史回補標記 retrospective，first_seen_at=null；即時觀測自本系統真正抓到內容後才建立 observed_live 版本。既有內容重抓不回推首次觀測時間。保留各版來源，archive 不覆蓋 live 觀測史；缺列／無訊息不自動撤銷先前明確的未來公告。資料適用於天然災害停班停課，未明示災害類型時不一律標成颱風，也不推定醫療院所停診。

records.csv 只代表該次來源觀測，並非已整合的完整未來行事曆。下游不能以最新 0 列 CSV 判定先前明日公告取消；需要 as-of 資料時，從不可變 live runs 按 cutoff 與適用日／範圍／時段選擇已觀測版本，或由下游另行整合原始觀測。未知不補 0。reparse 保留原始 fetched_at／first_seen_at，本次處理時間另放 attempted_at 或 parsed_at，不把重新解析視為首次觀測。

## 驗收、執行界線與交付

這次要求是**實作程式碼並進行實作範圍的靜態核對**。除非使用者另行明確要求，不主動執行測試、benchmark、模型、預測、完整 ETL、爬取全站、長期輪詢、PostgreSQL 連線／上傳或 NAS/server 寫入。可選用已保存官方來源的小型 fixture 說明預期結果；所有未執行項目標示 `NOT RUN`，不得將原始碼檢查寫成執行通過。此前研究曾全量抓取來源，不表示正式程式已執行驗證。

交付前檢查 CLI、四種來源路徑、時間／地區／時段／狀態拆分、未知帳本、版本追溯、斷點重跑、CSV/JSON 契約、manifest 一致性、PostgreSQL 正式表的 11 欄投影／過濾／去重與明確發布入口，以及錯誤退出碼是否實作到位。不要額外展開預測效果分析、模型實驗或未被要求的重構。

遵守繼承的 startup dependency、Codebase Memory 同步與 Git 指示。操作 Git 前，確認 `git rev-parse --show-toplevel` **正是此專案目錄**；若新目錄只是父 repo 內的空資料夾，不得在父 repo stage/commit，也不自行 init 或猜 remote。相關同步／commit／push 若適用而失敗，報告精確狀態。只提交相關程式與文件，不提交 raw/cache、CSV、JSON 輸出、日誌、憑證或全量研究產物。

最終回覆列出：實作檔案與行為、靜態核對結果、仍存在的具體程式缺口、`NOT RUN` 項目及真實同步／Git 狀態。完成授權範圍後停止。
