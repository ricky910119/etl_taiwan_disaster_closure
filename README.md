# etl_taiwan_disaster_closure

於 Windows 本機擷取臺灣天然災害停班停課公告，整理歷史資料與即時觀測版本；追溯檔留在本機，共享磁碟與 PostgreSQL 只放供模型使用的乾淨 11 欄資料。

| 文件／程式 | 用途 |
|---|---|
| [IMPLEMENTATION_GUIDE.md](IMPLEMENTATION_GUIDE.md) | CLI、解析規則、資料欄位、版本保存與發布契約 |
| [IMPLEMENTATION_PROMPT.md](IMPLEMENTATION_PROMPT.md) | 實作指令 |
| [來源解析報告](reports/停班停課來源解析.md) | 2026-11-12 全量來源盤點、官方反例與研究限制 |
| `main.py` | history／live／reparse／publish CLI、摘要與退出碼 |
| `fetch.py` | HTTP bytes、嚴格解碼、登入頁偵測、清單與公告頁結構 |
| `parse.py` | 日期、版型、地區範圍、時段與上班／上課狀態 |
| `storage.py` | 原始快照、不可變 run、CSV/JSON、latest_manifest |
| `publish.py` | 可選 PostgreSQL 發布（11 欄投影、過濾、去重、單一交易） |

## 使用方式

需要 Python 3.11+ 與 `requirements.txt`。以下指令在 Windows 本機執行。

```powershell
python main.py history --all
python main.py live --once
python main.py live --interval-seconds 300
python main.py reparse --input-dir .\data\history
```

兩個目錄分開：

| 參數 | 預設 | 內容 |
|---|---|---|
| `--output-dir` | `V:\Rserver\Disease_modle_data\disaster_closures` | **只有一個** `disaster_closure.csv`：與 PostgreSQL 相同的 11 欄乾淨資料 |
| `--work-dir` | 專案內 `data\`（`.gitignore` 排除） | 原始 HTML、不可變 run、snapshot／coverage／inventory、manifest、first_seen 索引、writer lock |

- 每個 `collection_status=ok` 的 run 結束後，只把 `parse_status=parsed` 且日期／縣市／範圍／時段明確的列併入 `disaster_closure.csv`；只新增、不改不刪，整檔在同目錄暫存後替換。抓取失敗的 run 不動該檔。
- 退出碼：`0` 抓取及解析完成；`1` 網路／認證／儲存／來源結構失敗；`2` 原文已保存但仍有 unparsed／conflict。
- 兩個目錄的上層必須存在（V: 已掛載）且可寫，否則失敗退出，不改存他處。同一 work dir 只允許一個 writer。
- `history --all` 每次重抓清單與公告頁；已保存過的附件 URL 預設沿用原始 bytes（中斷後可重跑），加 `--refetch-attachments` 則重新下載以偵測同 URL 的內容修訂。
- `reparse` 只讀 work dir 已保存的原文，並把新解析出的乾淨列併入 `disaster_closure.csv`。

server 讀取：`/media/sf_Eic02/Disease_modle_data/disaster_closures/disaster_closure.csv`（UTF-8 BOM）。`first_seen_at` 有值者為即時觀測版本，空值為歷史回補（只有事後日曆語意）；未知不補 0，無訊息不產生列。

## PostgreSQL 發布（只有明確指令才寫庫）

```powershell
$env:DISASTER_CLOSURE_PG_DSN = '<由使用者提供，不寫入 repo>'
python main.py publish --run-dir '.\data\history\runs\<snapshot_id>' --schema <schema>
```

與 `disaster_closure.csv` 相同的投影、過濾與去重規則寫入 `disaster_closure` 的 11 欄；只 INSERT、不 UPDATE／DELETE，整批交易，摘要寫入本機 `data\<channel>\publish_logs\`。資料庫連線、DDL 與上傳尚未執行（NOT RUN）。

## 研究產物

即時來源採用[人事行政總處中文即時頁](https://www.dgpa.gov.tw/typh/daily/nds.html)，歷史回補採用[官方歷史公告](https://www.dgpa.gov.tw/informationlist?uid=374)。擷取範圍是天然災害停班停課；來源未明示時不自行標成颱風。

研究曾遍歷當時的 51 頁、503 筆歷史公告；全量 HTML、HTTP 證據與探索性稽核保存在本機 `research_notes/停班停課來源解析/`，透過 `.gitignore` 排除。研究抓取不代表正式程式已執行驗證。
