# 人事行政總處歷史公告全量來源與解析研究

## 完整來源有多少，這次實際取得了什麼

### Takeaway

2026-11-12（臺北時間）實際遍歷官方全部 51 個列表頁，取得 503 個唯一公告 PID，與列表宣告的 503 筆完全一致。503 個公告頁與其 480 份中文 HTML 附件都已成功下載；這是完整來源取得與格式稽核，**不是宣稱完成生產用語意解析或建立無缺漏模型資料**。

### Cited Findings

- 官方入口為 `https://www.dgpa.gov.tw/informationlist?uid=374`，實際頁碼為同一路徑的 `page=N`。本次 51 頁均成功，去重後 503 個 PID，跨頁重複數 0；不得把 51 或 503 寫死進正式爬蟲。[官方列表](https://www.dgpa.gov.tw/informationlist?uid=374)
- 公告網址的主要身分是 PID，例如 `information?uid=374&pid=13130`。本次 503 公告均有可解析標題事件日，最早 2001-07-30，最新 2026-10-24；沒有同事件日的重複 PID。最早日期來自真正最末列表頁與公告，而非推算。[最末頁](https://www.dgpa.gov.tw/informationlist?uid=374&page=51)、[最早公告](https://www.dgpa.gov.tw/information?uid=374&pid=7004)、[最新公告](https://www.dgpa.gov.tw/information?uid=374&pid=13130)
- 公告組成為：479 個公告有中文附件，24 個公告只有正文；中文附件共 480 份，因 2020-08-10 的 PID 10246 有 `nds_1.html` 和 `nds_2.html` 兩份中文附件。不能任選第一個附件，更不能假定每公告恰有一份中文附件。[雙中文附件公告](https://www.dgpa.gov.tw/information?uid=374&pid=10246)、[正文型公告範例](https://www.dgpa.gov.tw/information?uid=374&pid=7066)
- 本次候選附件共下載 523 份：480 中文，加上 43 份舊版檔名不規則而額外取得的英文附件；**523 不是中文附件數，也不是官網全部中英文附件總數**。現代 `ndsE` 明確英文附件原先即排除，舊版英文可名為「英文版」、`2` 或 `*_e`；語言選取須看附件實際內容而非單靠檔名。[不規則舊附件範例](https://www.dgpa.gov.tw/information?uid=374&pid=7093)
- 480 中文附件全部可嚴格解碼，沒有 replacement-character 備援；其中 UTF-8 371、Big5 109。依本次 DOM 指紋粗分為：含 `table#Table` 的新版 291、無該 ID 的 UTF-8 舊版 80、Big5 舊版 109。這三桶是探索性指紋，不代表每桶內 HTML 完全相同。[新版範例](https://www.dgpa.gov.tw/information?uid=374&pid=13130)、[UTF-8 舊版範例](https://www.dgpa.gov.tw/information?uid=374&pid=7995)、[Big5 舊版範例](https://www.dgpa.gov.tw/information?uid=374&pid=7093)
- 所有 24 個正文型公告均在 2013 年，PID 清單為 7066–7089。正文實際包含縣市、鄉鎮／學校、民國年月日與停班停課文字，不是空公告。[正文型公告](https://www.dgpa.gov.tw/information?uid=374&pid=7066)
- 本次以最多 2 個 HTTP worker、每次成功請求後短暫間隔、失敗最多 3 次退避重試，保存原始 bytes、URL、最終 URL、HTTP status、content-type、SHA-256、抓取時間。這是本次研究的操作紀錄，正式程式需將速率與 timeout 設為可設定，而非假稱官網保證某速率。[來源列表](https://www.dgpa.gov.tw/informationlist?uid=374)

機器可核對證據：本目錄 `archive_manifest.json`（列表頁與公告逐筆清單、附件行列及全文、下載 metadata）、`archive_audit.json`（分層統計及反例）、`archive_statement_rows.json`（探索性粗分原文行）；原始 bytes／metadata 位於 `raw_archive/`。這些都是研究抓取產物，不能混同生產程式或提交成正式來源碼。

### Inferences

- 正式歷史回補須做「列表 → 公告頁 → 全部中文附件或正文 → 原文單位 → 語意紀錄」五層，不宜直接只抓列表或只抓 `nds.html`。
- 「完整」應至少分為清單完整性、下載完整性、解碼／DOM 完整性、語句覆蓋率、語意完整性、模型可用性。503/503 只能證明前兩層；未解析文字仍須輸出待處理，不可靜默丟掉。
- 成功快取可從原始 bytes 重新解析，不必每次整站重抓。公告 PID、附件 URL 與 bytes hash 應同時保留，附件版本不能只以事件日覆寫。

### Gaps

- 本次未把 503 公告轉成完整生產標準化事件，也未建立人工核可的 geography mapping。後述句型稽核刻意採嚴格小文法，未識別項均保留。
- 本次快取是 2026-11-12 官網可取得的版本，無法證明每個歷史時間點曾顯示的所有中間版本均被保留。
- 未檢驗官網長期 SLA、速率限制、維護時段或歷史內容未來是否仍會改動，不得宣稱即時／歷史資料永不修訂。

## HTML、日期、地區與狀態應如何解析

### Takeaway

歷年資料至少有編碼、表格版型、用詞、行政區名稱與附件型態差異；同一個 cell 也可包含不同日期、時段及地區的多個規則。正式解析必須保留原文與證據定位，將日期、範圍、時段、停班及停課狀態分別處理。

### Cited Findings

| 已直接觀察的情形 | 官方例子與實作含義 |
|---|---|
| 新版 `table#Table` | [PID 13130](https://www.dgpa.gov.tw/information?uid=374&pid=13130)：主要表格通常縣市、情形兩欄，後面還有併欄備註；備註不能被當縣市資料。 |
| 舊版三欄與 rowspan | [PID 6960](https://www.dgpa.gov.tw/information?uid=374&pid=6960)：區域、縣市、情形；「北部地區」等分區欄有跨列。不可固定取每列第 1、2 欄。 |
| `辦公` 舊詞與 `巿` 異體字 | [PID 6959](https://www.dgpa.gov.tw/information?uid=374&pid=6959)：詞義正規化可另建欄，但原文與原縣市名必須保留。 |
| 同格今天與明天 | [PID 12687](https://www.dgpa.gov.tw/information?uid=374&pid=12687)：花蓮縣光復鄉同格可有兩個日期。明天是附件／標題事件日 D+1，不是抓取日或公告上架日 D+1。 |
| 停班與停課不一致 | [PID 11485](https://www.dgpa.gov.tw/information?uid=374&pid=11485)：南投仁愛鄉有照常上班、停止上課，兩個狀態欄不可合併成單一 holiday。 |
| 多附件版本 | [PID 10246](https://www.dgpa.gov.tw/information?uid=374&pid=10246)：同一事件日兩個中文附件，應保留並比較附件頁內時間與適用內容；不可用檔名順序充當可信版本時序。 |
| 「前」與「起」差異 | [PID 10763](https://www.dgpa.gov.tw/information?uid=374&pid=10763)：有「晚上06:00前」；這是結束邊界，不是 18:00 起始，不應由關鍵字 `6:00` 一律轉起始時間。 |
| 多時段 | [PID 7025](https://www.dgpa.gov.tw/information?uid=374&pid=7025)：可同時指下午及晚上；不能粗轉半天 0.5。 |
| 同一天不同狀態 | [PID 7111](https://www.dgpa.gov.tw/information?uid=374&pid=7111)：上午達標、下午未達標，需拆出分時段紀錄。 |
| 全縣市規則與局部例外混在同格 | [PID 7061](https://www.dgpa.gov.tw/information?uid=374&pid=7061)：新竹縣的一般規則與尖石、五峰例外連在一起，不一定有 `<br>`。 |
| 精確時間、今日、學校清單 | [PID 7132](https://www.dgpa.gov.tw/information?uid=374&pid=7132)：可用「今日」、8時40分、鄉鎮市公所／多所學校名稱；不能把這些範圍全升格為縣市。 |
| 正文型公告 | [PID 7066](https://www.dgpa.gov.tw/information?uid=374&pid=7066)：狀態寫在公告正文，不能因無附件即視為缺資料或無停課。 |
| 尚未列入警戒區 | [PID 12744](https://www.dgpa.gov.tw/information?uid=374&pid=12744)：此語句不等同正常上班上課；須存未宣布／未知。 |
| 歷史公告上架日遲於事件日 | [PID 10640](https://www.dgpa.gov.tw/information?uid=374&pid=10640)：事件日 2021-04-13，而公告時間為 2021-05-06。本次可解析上架日期中最大相差 23 天，不能用上架日代替事件日或初次宣布時間。 |

探索性全表格稽核，對 480 中文附件的縣市資料 cell 取文字後以 text line 粗分，共保留 **7,910 行**：小文法可識別 7,164 行、未宣布類 522 行、未識別 224 行（147 個不同原文，涉及 70 公告）。未識別原文與 URL 全列於 `archive_audit.json → semantic_shape_audit.unknown_rows`。**7,910 是研究診斷單位，不是最後標準化事件數；它包含 HTML 原始碼排版換行，小文法成功也不代表其地區／時段／前後文已完全釐清。**24 正文型公告另列待處理，不計入這個表格句型分母。上述來源均可由 [完整列表](https://www.dgpa.gov.tw/informationlist?uid=374) 的 PID 及本地 manifest 核對。

### Inferences

正式 parser 建議依下列順序處理；這是由實際反例推導的實作規格，不是已完成的程式：

1. 以 HTTP bytes 保存來源，讀 HTML meta charset；嚴格解碼 UTF-8／Big5／CP950。解碼失敗要回報，不能用亂碼或 `errors=ignore` 假裝成功。
2. 分離正文、表格、附件清單及網站導覽；辨識資料表頭、縣市 cell、rowspan/colspan；排除頁尾法律／機關備註。
3. DOM 層保留 `<br>`、段落等真正邊界，摺疊原始碼 indentation 換行；再用規則拆複合句，不能只對 `get_text().splitlines()` 的結果直接產生事件。
4. 辨識該附件的頁首事件日，與公告標題事件日互核；不一致時回報衝突。解出今日／今天、明日／明天及明確年月日，另保留 `date_basis`。
5. 地區先保存表格縣市、原文 scope、範圍類型與多地點群組；可明確拆分才拆分。保留歷史縣市名，不直接把舊縣名逐字替換成現行市名；新舊縣市範圍合併應另有明確 mapping 契約。
6. 時段解為全天／上午／下午／晚間／多時段／明確起迄；「前」「起」「至」「含晚上」均須保留。只有時段標籤而無明確時間者，不虛構分鐘級時刻。
7. 各自判定 work/school 的 stop、normal、unknown；「已達／未達停止標準」可在完整文法下對應，不以 `停止` 字串是否出現作二元判斷。學制限定另存 school_scope，不能當全部學生均停課。
8. 縣市一般規則與局部例外並存，不把局部規則覆蓋成全縣市狀態。含糊／未完整命中的句子保留原文、來源定位、reason，不補 0、不靜默略過。
9. 先保留全部來源版本。若事後產生「當日最終狀態」視圖，規則和前一天預告、當天公告、同日多附件、修訂時間的優先順序必須明確，衝突不可任選。

### Gaps

- 147 個不同未識別原文尚未逐句人工核可。常見原因包含無換行的多範圍複合句、部分學制、特定機關／學校、前／後時間界線、多時段、括號註記及中文數字／時分寫法；其完整原文清單已保存，不應只支援表中幾個例子便宣稱全涵蓋。
- 小文法沒有完成學校名稱與鄉鎮邊界地理對應，也沒有根據縣市內人口、學生數或醫療量計算影響權重。
- 本次未用英文附件作全量交叉稽核；43 額外英文下載僅供之後參考，不是英文全面覆蓋。

## 撰寫爬蟲指南時必須保留哪些契約

### Takeaway

歷史回補應產生可重解析的來源證據與明確的未解析清單；即時擷取則另需保存每次觀察時間，供未來模型取得當時可知狀態。兩者可共用 parser，但歷史最終公告不能假冒即時 as-of 快照。

### Cited Findings

- 公告日與事件日可相差多日；同一份歷史附件可能同時載明 D 與 D+1 的決定。這些是不同時間欄，不可塞進單一 date。[日期差異公告](https://www.dgpa.gov.tw/information?uid=374&pid=10640)、[含明天的公告](https://www.dgpa.gov.tw/information?uid=374&pid=12687)
- 同一事件日有兩份中文附件、局部規則／學校名及未宣布文字均實際存在，證明來源身分、版本、scope、解析完整性需與模型日資料分開保留。[多版本公告](https://www.dgpa.gov.tw/information?uid=374&pid=10246)、[學校局部公告](https://www.dgpa.gov.tw/information?uid=374&pid=7132)、[未宣布範例](https://www.dgpa.gov.tw/information?uid=374&pid=12744)

### Inferences

- 最小原文來源紀錄：`source_kind、notice_pid、notice_url、attachment_url、attachment_name、source_sha256、encoding、fetched_at、notice_event_date、archive_published_date、source_updated_at_raw、source_updated_at、parse_version`。
- 最小解析紀錄：`record_id、source_sha256、source_locator、page_date、applicable_date、date_basis、city_raw、city_normalized、scope_raw、scope_kind、school_scope、work_status、school_status、period、start_time、end_time、raw_text、parse_status、parse_issue`。狀態採明確字串或 nullable 欄位，CSV 不以 0 代表未知。
- `fetched_at` 是本機收到來源的時間；`source_updated_at` 是來源顯示的更新時間；`archive_published_date` 是歷史公告上架日。三者不能相互替代，更不能聲稱來源更新時間就是首次宣布時間。
- 歷史完成條件應提供覆蓋摘要：官方總數／找到 PID／成功下載公告／中文附件成功數／正文型數／已解析原文單位／未知與衝突清單。HTTP 200 不等於資料完整，解析部分失敗不等於無停班停課。
- JSON 保存原始 metadata 與來源文字，原始 bytes 另留快取。CSV 為解析結果；每個 CSV 行均能追溯至來源 hash、原文定位與解析版本。可用人工覆核檔補特殊句，但需固定規則、來源 hash 與覆核註記，不能把隨意修正混成官網原文。
- 歷史公告供回補與事後特徵研究；依據抓取時點限制模型能看見的資料，必須由持續累積的即時版本建立。以歷史最終狀態做回測未來特徵，不能宣稱沒有資料洩漏。
- 此次 user 已指定 Windows 本機執行，輸出共享磁碟 `V:\Rserver\Disease_modle_data`，server 從 `/media/sf_Eic02/Disease_modle_data/` 讀取。程式應讓根路徑可設定，原始快取、歷史輸出、即時快照與 current view 分清目錄，寫入先同目錄暫存再 rename／replace，保留版本；server 讀取端以完成標記或 manifest 選已完整的一批，不讀半寫入檔。
- 本次為資料來源分析與指南交付；沒有生產爬蟲、資料庫、server 或模型作業的執行成果可聲稱。未來編碼驗證依使用者規範，未經要求不自動跑測試／完整 ETL。

### Gaps

- 共享磁碟上跨檔案發布的一致性與 Windows rename 行為尚未實測，指南應將完成 manifest 視為應實作契約，而不是已驗證保證。
- 目前無法由歷史公告重建所有歷史首次宣布時間與中間修訂；as-of 欄位在歷史資料中應允許 unknown，不能用猜的值補齊。
- 停班停課本身不保證是颱風造成，公告來源為天然災害集合；未來若需災害類型／颱風名稱，需另有可追溯的資料來源及關聯規則。
