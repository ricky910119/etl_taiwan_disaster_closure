# 停班停課爬蟲程式碼撰寫指南

本文件固定第一版實作契約。來源研究見[解析報告](reports/停班停課來源解析.md)；可直接使用的開發指令見 [IMPLEMENTATION_PROMPT.md](IMPLEMENTATION_PROMPT.md)。目前沒有正式爬蟲，以下 CLI、檔案及欄位均為待實作規格。

## 1. 執行環境與範圍

程式由 **Windows 本機**執行 HTTP 擷取與輸出；server 只讀已發布檔案。

| 項目 | 固定契約 |
|---|---|
| Repo | `etl_taiwan_disaster_closure` |
| Windows 預設輸出根目錄 | `V:\Rserver\Disease_modle_data\disaster_closures` |
| server 對應讀取位置 | `/media/sf_Eic02/Disease_modle_data/disaster_closures` |
| 正式資料格式 | JSON 快照、CSV、發布 manifest |
| 時區 | `Asia/Taipei`，時間戳一律含 `+08:00` |
| 即時入口 | `https://www.dgpa.gov.tw/typh/daily/nds.html` |
| 歷史入口 | `https://www.dgpa.gov.tw/informationlist?uid=374` |

提供可設定的 `--output-dir`，供使用者明確指定其他目錄或 UNC 路徑。V: 未掛載、權限不足或根目錄不可寫時明確失敗；不得自動改存 cwd、其他磁碟或建立名為 `V:` 的替代目錄。不猜測 UNC host/share，不將認證資料放入程式碼。

預設擷取流程維持檔案輸出；另提供第 6.3 節規定的可選 PostgreSQL 乾淨資料發布功能，只有明確發布指令才會寫庫。本次實作只做靜態核對，不實際連線或上傳資料庫。不連 SSH/server、不改既有模型或 `school_day_class` 代碼、不自動建立 Windows 排程。天然災害停班公告也不等同所有醫療院所停診。

## 2. 保持程式結構小而清楚

建議以 Python 3.11+、`beautifulsoup4` 與標準函式庫完成。HTTP 可直接使用 `urllib.request`；HTML 先使用 BeautifulSoup 的標準 `html.parser`，只有真實來源無法正確處理時才增加其他依賴。Windows 若選用 `zoneinfo.ZoneInfo('Asia/Taipei')`，須處理時區資料依賴；也可對輸出採明確 UTC+8 固定 offset。不要為尚未使用的 CAP/API 建立空殼介面。

```text
main.py          # history / live / reparse CLI、摘要、退出碼
fetch.py         # HTTP bytes、驗證、編碼、清單與附件探索
parse.py         # 日期、來源格式、地區、時段與狀態解析
storage.py       # 原始快照、版本、CSV/JSON、manifest 發布
publish.py       # 可選 PostgreSQL 發布：正式欄位投影、過濾與去重
requirements.txt
README.md
```

初期可將小型設定直接置於 CLI 與常數；不需要插件系統、通用工作流引擎、額外資料庫或分散式 worker。保留模組間簡單的純資料介面，以便離線重新解析已保存原文；PostgreSQL driver 僅供明確發布功能使用。

## 3. CLI 與執行行為

下列為必須實作的介面，**目前 NOT RUN，尚無對應程式**：

```powershell
# 本機手動擷取一次即時公告
python main.py live --once --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'

# 本機前景輪詢；Ctrl+C 正常結束，不建立 OS 排程
python main.py live --interval-seconds 300 --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'

# 動態列出並回補當時所有官方歷史公告；中斷後可重跑
python main.py history --all --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'

# 只讀已保存原始內容，以指定 parser 版本重新產生衍生資料
python main.py reparse --input-dir 'V:\Rserver\Disease_modle_data\disaster_closures\history' --output-dir 'V:\Rserver\Disease_modle_data\disaster_closures'
```

`live --once` 與 `--interval-seconds` 互斥；間隔、timeout、重試次數須為合理正數。輪詢採單一程序，不重疊執行抓取。預設建議每 300 秒一次，這是客戶端選擇，不宣稱官方有更新 SLA。單次完成後輸出來源、抓取時間、來源日期、狀態、筆數、未解析數及檔案位置；錯誤不可只印訊息後回傳成功。建議退出碼 `0=抓取及解析完成`、`1=網路/認證/儲存/來源結構失敗`、`2=原文已保存但解析部分未完成或存在衝突`；watch 模式記錄每次結果並在下一個間隔重試，Ctrl+C 不偽報來源失敗。

HTTP 設 timeout、有限重試及退避；預設順序下載，必要時最多兩個 worker。紀錄 HTTP 回應，**HTTP 200 之後仍檢查是否為登入、錯誤或預期來源頁**。重試失敗保存 URL 與原因，不轉成零筆事件。原始內容在解碼／語意解析之前保存，請勿讓 parser 失敗造成原文消失。

## 4. 歷史回補必須覆蓋每一種官方來源

### 4.1 清單、詳頁與版本

從官方清單動態取得分頁總數／下一頁與每個公告連結，以 PID 去重，保存標題、詳頁 URL、清單顯示日期、公告上架日期、標題事件日及全部附件連結。每輪保存清單快照與期望總數，完成後比較當輪唯一 PID 數及頁面數；若清單在擷取期間改變，重新核對清單，不能硬將缺漏補成成功。本次 503 筆／51 頁只是 2026-11-12 的觀察值，不能寫死為執行期上限。

逐 PID 取得詳頁與所有候選附件，以**內容語言、標題／表頭及檔案資訊共同辨識中文**，不能只按 `nds.html` 名稱挑一份。PID 10246 有兩個中文版本 `nds_1.html`、`nds_2.html`；兩者都必須保存，不得根據檔名後綴假設第二份較新或第二份是英文。附件的 Content-Type 可能為 `application/octet-stream`，不能因此直接丟棄實際 HTML。沒有附件時解析公告正文；目前已確認 24 筆此類來源。

source document 識別至少包含 PID、附件 URL／正文角色與內容 hash。相同 PID 可有多份中文版本；同一 URL 日後內容改變時保存新 hash 版本。以 URL/內容 hash 支援斷點重抓與離線重解析，仍保存每次抓取紀錄；不要用「日期已存在」略過修訂。沒有來源時間或明確取代關係時保留並列版本與衝突，不能用檔案順序推定權威版本。

### 4.2 解碼與 DOM

保存 HTTP 原始 bytes、URL、headers、hash、抓取時間與解碼方式。依 BOM／meta charset 等證據選擇解碼，歷史實例包含 UTF-8 與 Big5／CP950；遇矛盾或無法嚴格解碼時保留原始內容並標示失敗，不使用 `errors='ignore'` 或 replacement 字元掩蓋損壞。

支援實際觀察到的三類中文附件：新版 `table#Table`、舊版 UTF-8 table、Big5 舊 table；另有無附件正文路徑。不要以年份直接決定格式，也不要要求所有來源都存在 `id=Table`。表頭／欄名辨識需接受舊稱「辦公」、現稱「上班」及 `巿/市` 等字形差異；解析後保留原文。

先定位公告內容，排除導航、法規、備註與更新時間等非事件文字。新版備註位於同一個 table 的 colspan 列，不能將所有 tr 全當事件。若有 rowspan／合併格，只能依實際 DOM 關係延續縣市；無法定位則輸出未解析，不沿用不明的上一列。

保留 `<br>`、段落與儲存格的邏輯邊界；先折疊 HTML 原始碼縮排造成的空白／換行，再拆句。**不要將每個原始換行當作事件**。本次 7,910 單位只是探索性逐 cell text-line 粗分片段，包含排版換行，不能當作正式事件總數或驗收標準。

### 4.3 解析規則

| 面向 | 實作規則 |
|---|---|
| 民國年 | 明確轉西元年，驗證年月日有效；保留原始標題 |
| 日期互核 | 附件標頭日期與公告標題事件日互核；不一致時標 conflict，不能默選其中一個 |
| 事件日與上架日 | 分欄；清單日期／詳頁上架日期不代替公告適用日 |
| 今天／今日 | 使用該來源附件標頭的頁面基準日期；無可用標頭時才使用可核對的事件日並記錄依據 |
| 明天／明日 | 相對來源基準日加一天，跨月／跨年由日期函式處理；不相對抓取當日推算 |
| 時段 | `all_day/morning/afternoon/evening/from/until/range/unknown`；半日不自行填固定時刻 |
| 明確時刻 | 支援 `08:40`、`8時40分` 等已觀察寫法；上午／下午／晚上換算須有明確上下文 |
| 前、起 | 「晚上6點前」與「6點起」分別保留 until/from；不反轉邊界、不猜缺少的起訖 |
| 複合時段 | 同句上午與下午不同狀態須拆列；下午及晚上不能擴張成全天 |
| 上班／上課 | 分別解析；「照常上班、停止上課」不能合成單一停班停課旗標 |
| 已達／未達標準 | 只有句型明確指出對應項目時，分別正規化為 stop/normal，原句保留 |
| 尚未公布／未列警戒 | 狀態為 unannounced，不等於 normal |
| 地區與學校 | 全縣市、鄉鎮、村里、學校／機關或混合範圍分開；局部不擴為全縣市 |
| 多範圍同格 | 保留各範圍與後續句的對應；只在語法可確定時拆開同狀態的並列名稱 |
| 學制限制 | 「國中以下」等保留 school_scope_raw，school_status=partial；不代表全部學校停止上課 |
| 名稱正規化 | county_raw 保留歷史名稱；另欄做台/臺、巿/市字形整理，不默默套用現代縣市合併 |
| 無法唯一解讀 | 保留原文與來源，標記 unparsed/conflict，不使用模糊字串或 LLM 猜成正式特徵 |

同格常有全縣市預設再接局部例外。保留兩者範圍；若要形成指定鄉鎮的衍生結果，必須明確選用較具體且適用同日／時段的規則，無法消除矛盾則輸出 conflict。第一版不需建立完整全臺學校字典或人口加權比例。

### 4.4 完整性帳本

輸出逐 PID／source document 的 fetched、decoded、layout_identified、parsed/partial/unparsed、raw 位置與錯誤。對每個有意義的原始公告片段，必須能追溯到一筆以上輸出紀錄，或一項附原因的未解析／排除紀錄。導航、表頭和法規等排除項目有可檢查的規則；不得用空字串清理將難句丟失。

摘要分別統計：清單頁、唯一公告、正文型公告、候選／中文／英文附件、下載失敗、解碼失敗、格式未知、已解析／未解析片段、衝突、解析後紀錄數及適用日範圍。片段數與紀錄數可能不同；不要將簡單句形辨識當成地理／日期／時間均已解析的完成率。

## 5. 即時擷取與歷史版本並存

即時只讀中文官方頁的公告內容：頁面日期、來源更新時間、縣市 table 及頁面級狀態。第一版不依賴 NCDR 舊 RSS；本次該端點 HTTP 200 的內容為「請先登入會員」，官方 API 也要求 API KEY。不得將此種回應當成空 feed，也不得默默切到英文頁或 archive 最終版補成成功。

每次觀測都保存唯一 snapshot，包括無訊息與失敗結果。相同內容重抓仍有新的 fetched_at，但相同語意版本的 first_seen_at 應沿用系統首次觀測時間；第一次啟動只能從當下開始建立觀測史，不回推成官方首次公布時間。

保留 live 與 archive 來源及其版本。archive 是事後回補，不能覆寫既有 live 觀測史。明確的新公告可取代同範圍／日期／時段的舊狀態；新頁缺列或無訊息本身不構成既有明日公告的撤銷。HTML 沒有明確撤銷資訊時記錄未知或衝突。未來若另獲授權接 CAP，才新增 Actual／Test、Update／Cancel／references 的對應處理；不要先實作未經驗證的 CAP fallback。

模型讀取時先限制 first_seen_at/fetched_at 不晚於預測截點，再按 effective_date、範圍與時段選擇當時已觀測版本。歷史回補的官方上架時間、附件更新時間都不能證明當時已知；此類資料標示 `availability_basis=retrospective`，只承諾事後日曆語意。

**records.csv 是該次頁面觀測／公告列，不是已合併的完整未來行事曆。**server 不能只讀最新一份 0 列 CSV 就推論先前明日公告取消。需要完整 as-of 狀態的下游，應從不可變 live runs 中按預測 cutoff、effective_date、範圍與時段選擇可見版本，並沿用明確取代／撤銷規則；第一版也可只提供觀測資料，由既有下游另行整合。不為此新增複雜狀態系統，也不填補未宣布日期為 normal/0。

離線 reparse 必須保留原始來源的 fetched_at 與已存在的 live first_seen_at；這兩欄不以重新解析時間覆寫。新 run 的 attempted_at（或另增 parsed_at）表示本次處理時間，parser_version 表示新規則。從歷史 archive 重新解析仍是 retrospective，不能因今天重解析而改成 observed_live。

## 6. 固定資料欄位與空值語意

日期使用 `YYYY-MM-DD`；完整時間戳使用 ISO-8601 `+08:00`。JSON 真正未知使用 null；CSV 空值留空。狀態用明確列舉，不以空字串或 0 同時表示未知與正常。

### 6.1 snapshot.json

| 欄位 | 型別／定義 |
|---|---|
| schema_version, parser_version | 字串；分別標示輸出契約與解析規則版本 |
| snapshot_id, attempted_at | 唯一字串、帶時區時間；每次嘗試均產生 |
| source_channel | `live/archive` |
| source_url, source_notice_id, source_document_id | URL、PID／null、可識別來源版本的 id |
| fetched_at | 收到完整來源內容的時間；未取得回應時 null |
| source_page_date, source_date_basis | 頁面基準日與其來源位置／判定依據 |
| source_updated_at | 明示的來源更新時間或 null，非首次公告時間 |
| archive_published_at, archive_published_precision | 歷史上架值或 null；精度 `date/datetime/unknown` |
| http_status, content_type, encoding, content_sha256 | 真實 HTTP 與 bytes 解碼／雜湊資訊，取得不到則 null |
| raw_path | 原始 bytes 的相對路徑；不得指向會被覆寫的檔案 |
| source_documents | 逐來源 metadata 陣列；history 包含本輪全部正文／附件版本，各自保存上述來源身分、時間、HTTP、編碼、hash 與 raw_path |
| collection_status | `ok/http_error/auth_required/source_error/storage_error` |
| page_state | `announcements/no_messages/unknown` |
| parse_status | `complete/partial/failed`，與抓取成功分開 |
| records, row_count, unparsed_count, conflict_count, errors | 全部解析／未知列與可檢查的統計／原因 |

無訊息頁可有 `page_state=no_messages`、0 records、header-only CSV；這是正常讀取到頁面狀態，**不是所有縣市照常，也不是未來沒有事件**。格式不認識、尚未公布、抓取失敗各用其狀態表達。

live 的頂層來源欄位描述單一頁面；history 的頂層 source_url 指向列表入口，source_notice_id、source_document_id、raw_path 及單一來源時間欄位為 null，真正逐來源資訊放入 source_documents。history 頂層 fetched_at 表示本輪最後取得來源內容的時間，不能代替各紀錄／source document 自身 fetched_at；其 collection_status 與 parse_status 是全輪最差狀態的摘要。

### 6.2 records.csv 的固定欄位順序

```text
schema_version,parser_version,snapshot_id,record_id,source_channel,source_notice_id,source_document_id,row_index,statement_index,effective_date,source_page_date,source_date_basis,county_raw,county_name_normalized,scope_type,scope_raw,school_scope_raw,work_status,school_status,period,start_time,end_time,raw_text,parse_status,parse_reason,source_url,fetched_at,source_updated_at,archive_published_at,first_seen_at,availability_basis
```

`scope_type` 為 `county/town/village/institution/mixed/unknown`。`scope_raw` 即使為空也不能自行代表全縣市；由 scope_type 明確表示。`work_status` 為 `stop/normal/unannounced/unknown`；`school_status` 另允許 `partial`。公告列的 `parse_status` 為 `parsed/unparsed/conflict`，不同於快照的 complete/partial/failed。無法拆解的原文仍輸出為 unparsed 列，effective_date、county 等未知欄位可以 null／空，保留 row_index、statement_index 和原因供追查。`record_id` 在該 parser 版本下，由來源版本及片段／拆分位置穩定產生；不要用 date+county 當唯一鍵。

`availability_basis` 只用 `observed_live/retrospective`。live first_seen_at 是本系統第一次實際觀測到該版本的時間；archive 回補 first_seen_at=null，不能填事件日或歷史上架日。fetched_at 仍保存本次研究／回補真正取得內容的時間。

### 6.3 PostgreSQL 乾淨正式資料表

此節是使用者後續確認的資料庫契約；不改動前述 JSON／CSV 追溯格式。正式表名為 `disaster_closure`，連線與目標 schema 由明確設定提供，不能猜測現有正式 schema 或硬編碼憑證。只在獨立的明確發布指令中寫入；history、live、reparse 預設不寫資料庫。

| 正式欄位 | 型別／來源與語意 |
|---|---|
| date | date；取 effective_date，必須明確 |
| city | text；整理字形的縣市名，保留歷史行政區語意 |
| scope_type | text；county/town/village/school/agency，全縣市／鄉鎮／村里／學校／機關 |
| scope_name | text/NULL；明確局部範圍，county 時為 NULL |
| school_scope | text/NULL；取已辨識的學制限制，無限制時為 NULL |
| work_status | text；stop/normal/unannounced/unknown |
| school_status | text；stop/normal/partial/unannounced/unknown |
| period | text；all_day/morning/afternoon/evening/from/until/range |
| start_time | time/NULL；僅寫來源明確指定的開始時間 |
| end_time | time/NULL；僅寫來源明確指定的結束時間 |
| first_seen_at | timestamptz/NULL；live 保留系統首次觀測此版本時間，archive 為 NULL |

正式表僅上述 **11 欄**。`effective_date → date`、`county_name_normalized → city`、`scope_raw → scope_name`、`school_scope_raw → school_scope` 必須明確投影；檔案層的 institution/mixed/unknown 範圍，只有能確定拆分／對應到正式 scope_type 時才發布，不能猜成學校或機關。

原始 HTML、公告原文、來源 URL、HTTP headers、hash、snapshot ID、parser 版本、解析狀態／錯誤與日誌全部留在 JSON／研究／診斷檔案，不新增至正式表，也不把帶這些欄位的 records.csv 整份直接寫庫。

發布條件與行為：

- 僅發布 parse_status=parsed、日期／縣市／範圍／時段明確且無衝突的紀錄；unparsed/conflict 及無法判定範圍／時段的紀錄留在檔案，列出排除原因與筆數。
- 已明確解析的 unannounced、來源未提供對應狀態的 unknown 可保留；這不等於允許未解析列混入正式表。未知不補 normal/0。
- 無訊息不產生資料列；局部、學制限定與半日保留原義，不能擴成全縣市／全天。未明示的時刻用 NULL，不能自行設定半日邊界。
- 重跑相同資料須冪等去重。版本矛盾無法消解時不任意覆寫；歷史回補不能覆寫即時觀測版本，first_seen_at 的 NULL 不得補成事件日或本次上傳時間。
- 無訊息、抓取失敗或部分解析輸出不得觸發全表替換或刪除既有公告。發布使用批次交易，失敗回滾並明確回報，不以部分寫入冒充成功。
- 發布摘要在檔案／日誌列出輸入、符合條件、排除、去重及實際寫入筆數，不為了這些統計擴充正式表。

本次只要求寫出發布程式並靜態核對；資料庫連線、DDL 與實際上傳均為 NOT RUN，除非使用者另行明確要求執行。

## 7. 共享磁碟檔案與發布契約

> **2026-11-12 使用者變更：** 共享磁碟 `V:\Rserver\Disease_modle_data\disaster_closures` 只放一個乾淨的 `disaster_closure.csv`（與第 6.3 節 PostgreSQL 相同的 11 欄、過濾與去重規則）。下列 raw、runs、manifest 等追溯結構改存 Windows 本機 `--work-dir`（預設專案內 `data\`），不上共享磁碟、不進資料庫。

```text
disaster_closures/
  live/
    runs/<snapshot_id>/
      source.bin
      snapshot.json
      records.csv
    latest_manifest.json
  history/
    raw/<source_document_id>/...
    runs/<snapshot_id>/
      snapshot.json
      records.csv
      inventory.json
      coverage.json
    latest_manifest.json
```

history run 的 snapshot.json 可包含資料集層摘要及 source document 清單，records.csv 合併該次回補所有版本；逐來源 metadata／raw 仍可追溯，coverage.json 列出每個 PID/document 的完整性。live run 通常只有一份頁面。JSON 為 UTF-8；CSV 為 `utf-8-sig` 並使用標準 CSV quoting，支援原文內逗號、引號與換行。raw 保存原始 bytes，不用重新編碼的 HTML 取代。

每個 run 不可變。先在目的 run 目錄寫暫存 raw、JSON、CSV 與帳本，flush／關閉後改成正式檔名；計算 JSON/CSV 的 hash、筆數並完成該 run，最後在同一目的目錄以暫存 manifest 替換正式 manifest。重新解析建立新的 parser_version/run，不修改舊 raw 與輸出。

單一 latest_manifest 至少固定以下結構：

```json
{
  "schema_version": "1",
  "attempt": {
    "snapshot_id": "...",
    "attempted_at": "2026-11-12T10:31:12+08:00",
    "fetched_at": "2026-11-12T10:31:12+08:00",
    "collection_status": "ok",
    "page_state": "no_messages",
    "parse_status": "complete",
    "row_count": 0,
    "unparsed_count": 0,
    "conflict_count": 0,
    "snapshot_path": "runs/.../snapshot.json",
    "records_path": "runs/.../records.csv",
    "snapshot_sha256": "...",
    "records_sha256": "..."
  },
  "last_success": {
    "snapshot_id": "...",
    "attempted_at": "2026-11-12T10:31:12+08:00",
    "fetched_at": "2026-11-12T10:31:12+08:00",
    "collection_status": "ok",
    "page_state": "no_messages",
    "parse_status": "complete",
    "row_count": 0,
    "unparsed_count": 0,
    "conflict_count": 0,
    "snapshot_path": "runs/.../snapshot.json",
    "records_path": "runs/.../records.csv",
    "snapshot_sha256": "...",
    "records_sha256": "..."
  }
}
```

last_success 的成功條件為 collection_status=ok 且 parse_status=complete；合法 no_messages 可符合，但不產生正常縣市紀錄。第一次沒有成功資料時 last_success=null。失敗或部分解析 run 仍可發布 attempt，last_success 原值及其時間不得刷新；不得用空正常結果蓋掉舊成功。若連共享磁碟也無法寫入，只能保留原 manifest 的舊時間並明確非零退出／記錄本機錯誤。

server 讀者每次只讀取一次 manifest，選擇其中同一 snapshot_id 的不可變檔，驗證 hash／筆數並檢查狀態與 age；不要分別讀不同批次的 latest.json/latest.csv。`max_age_seconds` 由實際模型排程設定；過期或 attempt 失敗時回報不可用，不默默把 last_success 視為當前正常。是否明確允許帶標示使用舊成功資料由下游決定，本爬蟲不代做模型決策。

同一 output root 只允許一個 writer；啟動第二個 writer 時明確拒絕或要求使用另一目錄。manifest 的替換與不可變檔設計降低跨檔混批風險；實際 SMB/NAS rename、權限與斷線行為尚未驗證，不能宣稱具資料庫交易保證。

## 8. 實作完成的靜態核對與交付

在使用者未另行授權執行前，只做原始碼與需求逐項核對，不主動跑 pytest、單元測試、benchmark、模型、完整 ETL、長期輪詢、PostgreSQL 連線／DDL／上傳或 NAS/server 寫入。真實 fixture 可從已保存來源選出少量必要片段，附官方 URL、解碼與預期語意；不要複製全量研究資料到 Git，也不要編造執行結果。

靜態核對至少涵蓋：新版/舊UTF8/Big5/正文四路、民國年、今日/明日、原始碼換行與 DOM 邊界、上午下午複合句、時刻前/起、學制與局部範圍、兩份中文版本、明確正常/未公布/無訊息/認證失敗的區別、未知帳本、歷史與 live 時間可得性、共享路徑失敗、不可變 run 與單一 manifest、斷點重跑、PostgreSQL 11 欄投影／過濾／去重／交易／明確發布入口及失敗退出碼。這些是應對照的案例，不代表測試已執行。

交付說明列出實作檔案、具體行為、靜態核對結果、尚存的程式缺口及 `NOT RUN` 項目。遵守繼承的 Codebase Memory／Git 同步要求，只提交相關程式與文件；不提交 raw/cache、資料輸出、認證或日誌。操作 Git 前確認 `git rev-parse --show-toplevel` 正是此新專案；若空目錄繼承父目錄 repo，禁止在父 repo stage/commit，也不自行 init 或猜 remote。沒有獨立 repo、remote 或同步失敗時報告真實狀態。
