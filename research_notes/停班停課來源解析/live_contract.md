# 即時來源與模型用資料契約

調查時間：2026-11-12（Asia/Taipei）。本文件是來源研究與後續實作建議，並非已完成的爬蟲。使用者指定 Windows 本機擷取，輸出 JSON 快照與 CSV 至共享磁碟；不在本次階段加入 PostgreSQL、改動既有模型或建立排程。

## 1. 哪個官方來源可以直接作為即時擷取入口？

### Takeaway

2026-11-12 10:31（+08:00）直接 HTTP 檢查確認：人事行政總處中文即時頁可匿名讀取；NCDR 舊停班停課 RSS 端點回傳 HTTP 200，但內文是要求登入的警告。最低依賴的實作應先抓 DGPA 中文 HTML；NCDR CAP 僅列為取得正式授權後的後續選項。

### Cited Findings

- 正式即時入口為 [DGPA 中文即時頁](https://www.dgpa.gov.tw/typh/daily/nds.html)。本次直接取得 HTTP 200、Content-Type `text/html`、UTF-8 HTML；抓取於 `2026-11-12T10:31:12.8733843+08:00`。原始證據：[live_http_evidence.json](live_http_evidence.json)、[live_dgpa_snapshot.html](live_dgpa_snapshot.html)。
- 該次頁面標題日期為民國 115 年 11 月 12 日；頁面更新時間為 `2026/11/12 10:22:15`；公告區顯示「無停班停課訊息」。這是頁面級狀態，該快照沒有逐縣市明確正常的資料列。[官方即時頁](https://www.dgpa.gov.tw/typh/daily/nds.html)
- 可定位的 DOM 是 `div.Header_YMD`、包含更新時間的 `h4`、`table#Table`、`tbody.Table_Body`。表頭是「縣市名稱／是否停止上班上課情形」。備註也是該 table 內的一個 colspan 資料列，因此不能把 table 的每個 tr 都當作縣市公告。[官方即時頁](https://www.dgpa.gov.tw/typh/daily/nds.html)
- 同時期[英文即時頁](https://www.dgpa.gov.tw/typh/daily/ndse.html) 顯示 `Work and Classes as Usual`，並沒有逐縣市清單。中英文頁不能混合拿來補判定；中文頁的無訊息狀態應原樣保存。
- [政府開放資料集 20457](https://data.gov.tw/dataset/20457) 仍列出 NCDR RSS URL；但直接 GET [舊 RSS 端點](https://alerts.ncdr.nat.gov.tw/RssAtomFeed.ashx?AlertType=33) 取得的是 `application/xml; charset=utf-8`，內文為 `<WarningMessage><Warning>請先登入會員。</Warning></WarningMessage>`。此結果是驗證失敗，不能被當成「0 筆事件」。同一批 HTTP 證據已保存。
- [官方 Swagger JSON](https://alerts.ncdr.nat.gov.tw/api_swagger/swagger.json) 本次可下載，說明明載操作 API 需要 API KEY；`/api/datastore` 的 `apikey` 與 `format` 為必填，還有 `capcode`、`govcode`、`countycode`、生效／到期時間、limit／offset 等參數。未持有使用者 API KEY，未測試授權後回應；不得宣稱已完成 API 介接。官方規格的本地副本：[live_ncder_swagger_response.txt](live_ncder_swagger_response.txt)（檔名拼字為保存時名稱，不代表另一資料來源）。
- DGPA 頁面列明資料由各縣市政府提供，且「醫療」等特殊機關沒有一般停止上班的適用。因此，政府停班公告可作事件特徵，不能直接轉成所有醫療院所停止服務的標記。[官方即時頁備註](https://www.dgpa.gov.tw/typh/daily/nds.html)
- NCDR 曾公開說明 2025-09-17 的 CAP 停班停課訊息為 `Test`。若未來加入 CAP，至少要排除測試／演習／草稿等非 Actual 訊息，並正確處理更新／撤銷，不能看到停班文字就納入。[NCDR 2025-09-18 澄清](https://www.ncdr.nat.gov.tw/Message/MessageView?itemid=6102&mid=70)

### Inferences

以下為本專案設計判斷，並非官方保證：

1. 第一版以 DGPA 中文 HTML 為唯一即時來源，可避免依賴尚未具備的會員／API 權限。歷史公告回補另走 archive 路徑；不要在即時抓取失敗時靜默改用歷史最終版。
2. `Header_YMD` 是頁面日期，`source_updated_at` 是頁面更新標記，兩者都不等於某縣市第一次宣布的時間。
3. 應由結構化 parser 提取公告區；不要對整個 HTML 全文搜尋「停止上班」判斷事件，否則備註／說明／法規文字會產生偽陽性。
4. 應擷取 response bytes、HTTP headers、內容雜湊及解碼方式。優先依實際 BOM／宣告 charset 解碼，遇不一致保留原始 bytes 並明確失敗；避免 PowerShell 將 UTF-8 當成本機編碼後再重新編碼。本次直接使用 `[Text.Encoding]::UTF8.GetString(response.RawContentStream.ToArray())` 取得可讀中文，而直接查看 `.Content` 曾出現亂碼。
5. 先提供單次與持續輪詢 CLI；輪詢間隔建議預設 300 秒並可設定。這是客戶端抓取頻率，不宣稱官方有固定更新頻率／延遲 SLA，也不在使用者未要求時建立 Windows 排程。

### Gaps

- 當前即時頁恰為無訊息狀態，本次沒有實測「有停班停課、多縣市、明天預告」的 live 回應；應以 archive 研究確認的真實附件作解析規格參考，不能宣稱已用現行 live 災害事件驗證。
- NCDR API KEY、登入方式、授權後 CAP 與即時 HTML 的延遲／一致性未驗證。舊公開資料集仍掛著 URL，不代表現在匿名可用。
- 未存取 V: 共享磁碟、未在 server 執行任何程式、未寫入資料庫、未跑模型或測試。共享磁碟可用性與實際發布行為須在使用者明確要求執行時確認。

## 2. 模型可使用的最小資料契約是什麼？

### Takeaway

保存「來源快照＋逐項公告」，以觀測當下的版本作為依據。適用日期、抓取時間、來源更新時間、歷史上架日期必須分欄；未知、尚未公布、無訊息、擷取失敗均不可自動補成正常上班上課。

### Cited Findings

- DGPA 即時頁以頁面日期搭配公告文字，並保留更新時間；頁面也明列可能在前一晚、凌晨或當日其他時段發布決定，因此僅用一個日期無法描述資訊在何時可取得。[官方即時頁](https://www.dgpa.gov.tw/typh/daily/nds.html)
- 本次無訊息頁沒有逐縣市資料，且中文與英文使用不同頁面級文字；將缺列縣市展開成 22 縣市正常是額外推論，沒有本次來源證據。[中文](https://www.dgpa.gov.tw/typh/daily/nds.html)、[英文](https://www.dgpa.gov.tw/typh/daily/ndse.html)
- 已下載的 HTTP 證據顯示「HTTP 200」本身不足以代表可用事件資料（NCDR RSS 要求登入）。[舊 RSS](https://alerts.ncdr.nat.gov.tw/RssAtomFeed.ashx?AlertType=33)、[本次 HTTP 證據](live_http_evidence.json)

### Inferences

下列是建議固定成 schema v1 的實作規格，需由最終指南與 archive 研究統一欄位名稱。全部時間戳使用 ISO-8601 並明列 `+08:00`；日期單獨用 `YYYY-MM-DD`。

**快照層（JSON 包裝與 manifest）**

| 欄位 | 定義 |
|---|---|
| `schema_version`、`parser_version` | 檔案契約及 parser 版本；重新解析可識別版本 |
| `snapshot_id` | 每次抓取的唯一識別碼，快照不可覆寫 |
| `source_channel` | `live` 或 `archive` |
| `source_url`、`source_notice_id` | 來源網址及 archive PID（若有） |
| `fetched_at` | 本機實際收到內容的時間；不可用頁面日期代替 |
| `source_page_date` | 從來源標頭／事件標題提取的日期 |
| `source_updated_at` | 來源頁明示的更新時間；沒有就 null |
| `archive_published_at` | archive 明示的上架時間／日期；沒有就 null，日期精度應另外標註 |
| `http_status`、`content_type`、`encoding`、`content_sha256` | 追溯取得的實際內容 |
| `collection_status` | `ok / http_error / auth_required / parse_error` 等明確結果 |
| `page_state` | `announcements / no_messages / unknown`；不要用布林是否放假描述整頁 |
| `records`、`unparsed_count`、`errors` | 結構化公告、未解析數及錯誤摘要 |
| `raw_html` 或不可變原始內容路徑 | 支援日後重新解析，不以清理後文字取代原始來源 |

**公告層（CSV 一列為一個地區 × 適用日 × 適用時段的公告項目）**

| 欄位 | 定義／規則 |
|---|---|
| `snapshot_id`、`row_index`、`statement_index` | 回到該快照的原始表格列與分句位置 |
| `effective_date` | 公告真正適用日；「明天」為來源頁基準日 +1；不以 fetched_at 的日期作基準 |
| `county_raw` | 原始縣市名稱；歷史縣市不任意改寫成現代縣市 |
| `scope_type`、`scope_raw` | 全縣市、鄉鎮、學校、混合、未知；原文字串保留 |
| `work_status` | `stop / normal / unannounced / unknown` |
| `school_status` | `stop / normal / partial / unannounced / unknown`；學制限制不能當全部停課 |
| `period` | `all_day / morning / afternoon / evening / from / until / range / unknown`；只解析有明確規則者 |
| `start_time`、`end_time` | 有可確定時刻才填；半日不硬轉成自行假定的時刻 |
| `raw_text` | 原始地區與狀態句，保留可核對文字 |
| `parse_status`、`parse_reason` | `parsed / unparsed / conflict` 及原因 |
| `source_url`、`fetched_at`、`source_updated_at` | CSV 自身能追溯，不依賴讀者另 join 才知道抓取時間 |
| `first_seen_at` | 該 live 公告版本第一次被本系統實際觀測的時間；archive 回補不要偽造歷史值 |

**不可省略的語意**

1. 各種時間分開：
   - `effective_date`：事情適用哪一天。
   - `fetched_at`：本次何時拿到內容。
   - `source_updated_at`：頁面自稱何時更新；不得等同首次公布時間。
   - `archive_published_at`：歷史網頁何時上架；不得等同當時縣市公告時間。
   - `first_seen_at`：此系統實際觀測到這個 live 版本的最早時間；之後相同內容重新擷取不得把它往前推。
2. `no_messages` 快照可以有 0 筆 records、CSV 保留表頭。server 必須讀 manifest 的狀態與筆數；0 筆不是 22 縣市 `normal`，也不是明天已確定沒有颱風假。
3. 只在官方明示正常時產生 `normal`。未出現、尚未宣布、解析失敗、來源驗證失敗均不當作 0。
4. 一格可能同時包含今天／明天、上午／下午、不同鄉鎮／學校或上班／上課不同狀態。先分離適用範圍，再分離日期與時段；不能用整格一個二元值概括。
5. 當規則無法唯一判定時輸出 `unparsed` 與原文，不以模糊文字比對或 LLM 猜測成正式模型特徵。同一地區／日／時段有互斥內容則標記 `conflict`。
6. county／scope 與上課／上班分別保留；此專案產生事件資訊，不改動既有 `school_day_class` 的 0–3 代碼，也不推定停診或疾病機制。
7. 當前資料是「天然災害停班停課」，若來源未明示災害類型，不得一律標為颱風。
8. 空值在 JSON 用 null；CSV 留空。使用 `unknown` 等列舉表達狀態，避免空字串同時承擔「無範圍＝全縣市」與「解析不到範圍」。
9. 同一內容重抓保留每次快照的 fetched_at，語意去重可以利用內容 hash；沒有官方 revision id 時，不推測跨日或不同 PID 為同一事件。不要用單一 `date + county` upsert 丟掉局部範圍、預告或半日狀態。
10. 正式讀取應選擇「截至預測截點已觀測、適用該日／範圍／時段」的最新有效 live 版本；不能將事後 archive 最終版當作當時已知版本。沒有當時快照的歷史回補只能提供**事後日曆標記**，不能保證 point-in-time 回測。
11. 若來自新快照的相同範圍明確改成正常，可作狀態更新；新快照中缺列或整頁無訊息不自動構成既有未來公告的撤銷。撤銷／被取代必須有明確來源或待審核規則，不能靜默猜測。

### Gaps

- 現有 HTML 不提供可保證的「每個縣市首次公布時間」欄位；只有自系統啟用後持續保存 live 觀測，才能累積可追溯版本。
- 完整行政區／學校字典及歷史縣市合併對照未在本研究建立；第一版保留原文、明確 scope，不擅自把部分鄉鎮換算成全市受影響比例。
- 適用日期、文字分句與語法的完整覆蓋率依 archive 全量研究；本 live 契約沒有獨立執行全歷史 parser，也沒有推測其完整成功率。
- 模型的「可接受資料新鮮度」由實際預測排程決定；本專案可提供 `max_age_seconds` 設定與狀態，不能自行把所有過期資料當成正常。

## 3. 如何從 Windows 發布到共享磁碟，供 server 穩定讀取？

### Takeaway

單次抓取輸出一組不可變 JSON／CSV，完成後最後發布一個 manifest 指向該組。server 只從 manifest 找到同一 snapshot_id 的檔案，再檢查狀態、新鮮度與完整性；避免分別覆寫 latest.json、latest.csv 而讀到不同批次。

### Cited Findings

- 使用者指定 Windows 目的地 `V:\Rserver\Disease_modle_data\`，server 對應 `/media/sf_Eic02/Disease_modle_data/`；本專案建議子資料夾 `disaster_closures`。這是使用者提供的環境契約，尚未實測掛載與寫入。
- 本次研究只讀取官方公開 HTTP、保存 repo 內來源證據，未操作共享磁碟或 server。此限制與已做項目以 [live_http_evidence.json](live_http_evidence.json) 為憑；該檔沒有 NAS／資料庫／程式實作執行結果。

### Inferences

**最小輸出布局（建議，尚未實作）**

```text
V:\Rserver\Disease_modle_data\disaster_closures\
  live/
    runs/<snapshot_id>/
      snapshot.json
      records.csv
    latest_manifest.json
  history/
    ... archive 研究與實作指南統一的 raw / manifest / records 檔案 ...
```

server 的對應根路徑：

```text
/media/sf_Eic02/Disease_modle_data/disaster_closures/
```

- `snapshot.json`：UTF-8，含上述 metadata、原始來源或原始來源的不可變路徑、records 與明確錯誤。
- `records.csv`：UTF-8 **BOM**（Python `utf-8-sig`），固定欄位順序，正常引用含逗號、引號與換行的原文，空資料仍寫 header。
- 每個 run 使用唯一 id，JSON／CSV 內都帶同一 id。每個快照完成後不再修改；重新解析應產生新 parser 版本的衍生結果並保留原始來源。
- 最後發布 `latest_manifest.json`，至少包含：schema_version、snapshot_id、fetched_at、source_updated_at、collection_status、page_state、parse_status、row_count、unparsed_count，以及指向該組 snapshot.json／records.csv 的**相對路徑**與雜湊。
- JSON／CSV 先在目的共享磁碟的同一 run 目錄寫暫存檔，flush／關閉後替換為正式檔；確認兩個檔案皆完成，再用同目錄暫存 manifest 替換正式 manifest。不可把「連續替換兩個 latest 檔」宣稱成跨檔原子交易。
- server 每次只讀一次 manifest，依其相對路徑開啟不可變檔案，再比對 snapshot_id、row_count／hash。不要拼湊多次 manifest 的不同欄位，也不要掃目錄挑檔案時間最新的 CSV。
- SMB 在實際 NAS／掛載上的 rename 可見性、寫入中斷與權限行為尚未驗證。設計以上述 manifest 一致性及讀者檢查為保護，不宣稱網路共享磁碟具有完整交易保證。
- 抓取或解析失敗也必須保存 attempt 的結果；若仍能寫共享磁碟，可發布指向失敗 run 的 manifest（失敗 JSON＋有 header 的空 CSV）。不能將舊成功輸出偽裝為本次成功。若共享磁碟本身不可寫，保留上一次已完成 manifest，不更新其時間；本機非零退出／錯誤日誌，server 依 manifest 年齡判斷不可用。
- V: 未掛載、權限不足、目的路徑不可寫應明確失敗；禁止自動改存 cwd 或建立名稱看似 `V:` 的本地替代資料夾。可允許使用者明確指定 `--output-dir`，包括將來由其提供的 UNC 路徑。
- 輪詢避免同一 output root 多 writer 同時發布 manifest：單程序輪詢即可，不需要分散式系統。若同時執行第二份，應明確拒絕或由使用者選擇另一 output root。
- repo 只存程式、規格與必要的小型 fixture；來源快照、歷史全量資料、cookies、API key、運行日誌、暫存產物不納入 Git。

**預計 CLI 形狀（交付 coding agent 的規格，不是已存在的命令；NOT RUN）**

```powershell
# 從 Windows 本機專案目錄執行；Python 檔名由最終指南固定
python main.py live --once --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
python main.py live --interval-seconds 300 --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
python main.py history --all --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
```

- `history --all` 必須動態列出所有頁／PID、保存抓取與解析完整性；不能硬編碼「目前 503 筆」，也不能把擷取失敗當作沒有公告。
- `live --once` 供手動或之後由使用者自行掛排程；`live --interval-seconds` 為前景程序，Ctrl+C 可結束。參數互斥與間隔／timeout 範圍須驗證。
- Windows 本機負責 HTTP 與共享磁碟寫入，server 僅讀產物；不產生 SSH 指令，不要求 server 執行 crawler，不自動建立排程。
- source 診斷可離線對已有 HTML 重新解析；不主動跑 pytest、ETL、benchmark、模型或預測作業。使用者目前要求的是研究報告與 coding prompt，程式實作／部署／長期輪詢不屬於本次已完成範圍。

### Gaps

- V: drive mapping 與 server path 的實際一致性、SMB 版本／原子 rename 實際語意、現有 server 的讀檔方式、未來執行帳號與排程環境尚未知；指南應將其列為部署前確認事項，不能在沒有實測時宣稱已可上線。
- 若 Windows 排程帳號看不到互動式使用者的 V:，使用者可能需要提供該共享資料夾的 UNC 路徑。這是部署待確認事項，本研究不猜測 UNC host/share，也不要求憑證寫入 repo。
- API KEY 或登入 session 日後若啟用，需另確認官方授權與存放方式。第一版不為未申請的 API 增加空殼介面、帳號流程或隱藏 fallback。

