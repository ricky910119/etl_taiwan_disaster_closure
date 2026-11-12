# etl_taiwan_disaster_closure

於 Windows 本機擷取臺灣天然災害停班停課公告，整理歷史資料與即時觀測版本，將 JSON 快照及 CSV 寫入共享磁碟，供 server 與預測模型讀取。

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

需要 Python 3.11+ 與 `requirements.txt`。以下指令在 Windows 本機執行；尚未實際執行驗證（NOT RUN）。

```powershell
python main.py live --once --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
python main.py live --interval-seconds 300 --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
python main.py history --all --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
python main.py reparse --input-dir 'V:\Rserver\Disease_modle_data\disaster_closures\history' --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
```

- 退出碼：`0` 抓取及解析完成；`1` 網路／認證／儲存／來源結構失敗；`2` 原文已保存但仍有 unparsed／conflict。
- `--output-dir` 的上層目錄必須存在（V: 已掛載）且可寫，否則失敗退出，不改存他處。同一 output root 只允許一個 writer（`.writer.lock`）。
- `history --all` 每次重抓清單與公告頁；已保存過的附件 URL 預設沿用原始 bytes（中斷後可重跑），加 `--refetch-attachments` 則重新下載以偵測同 URL 的內容修訂。
- `reparse` 只讀已保存的原文：`history` 產生新的 history run 並更新 manifest；`live` 的重新解析輸出到 `live/reparse/<snapshot_id>/`，不覆蓋最新觀測 manifest。

server 對應讀取根目錄：`/media/sf_Eic02/Disease_modle_data/disaster_closures`。讀者每次讀一次 `live/latest_manifest.json` 或 `history/latest_manifest.json`，依同一 snapshot_id 的相對路徑開檔並驗證 hash／筆數、狀態與時間。`records.csv` 是單次來源觀測，不是合併後的未來行事曆；0 列不代表先前公告撤銷。

## PostgreSQL 發布（只有明確指令才寫庫）

```powershell
$env:DISASTER_CLOSURE_PG_DSN = '<由使用者提供，不寫入 repo>'
python main.py publish --run-dir 'V:\Rserver\Disease_modle_data\disaster_closures\history\runs\<snapshot_id>' --schema <schema>
```

只發布 `parse_status=parsed` 且日期／縣市／範圍／時段明確的紀錄，投影為 `disaster_closure` 的 11 欄；只 INSERT、不 UPDATE／DELETE，整批交易，摘要寫入 `<channel>/publish_logs/`。資料庫連線、DDL 與上傳尚未執行（NOT RUN）。

## 研究產物

即時來源採用[人事行政總處中文即時頁](https://www.dgpa.gov.tw/typh/daily/nds.html)，歷史回補採用[官方歷史公告](https://www.dgpa.gov.tw/informationlist?uid=374)。擷取範圍是天然災害停班停課；來源未明示時不自行標成颱風。

研究曾遍歷當時的 51 頁、503 筆歷史公告；全量 HTML、HTTP 證據與探索性稽核保存在本機 `research_notes/停班停課來源解析/`，透過 `.gitignore` 排除。研究抓取不代表正式程式已執行驗證。
