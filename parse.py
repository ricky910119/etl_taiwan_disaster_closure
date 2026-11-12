"""停班停課公告解析：日期、版型、地區範圍、時段與上班／上課狀態。

只接受能明確對應的句型；其他片段一律輸出 unparsed／conflict 與原文及原因，不猜測。
"""
import re
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from bs4 import BeautifulSoup

PARSER_VERSION = '1.0.0'
TPE = timezone(timedelta(hours=8))  # Asia/Taipei 固定 +08:00，免除 Windows tzdata 依賴

BOUNDARY = ''  # 私用字元：標記 <br>／區塊的邏輯邊界，不會被 \s 折疊
BLOCK_TAGS = ['p', 'div', 'li', 'ol', 'ul', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'tr', 'table']
STATUS_WORD = {'停止': 'stop', '照常': 'normal'}
PERIOD_WORD = {'上午': 'morning', '下午': 'afternoon', '晚上': 'evening', '晚間': 'evening'}

ROC_DATE_RE = re.compile(r'(\d{2,4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日')
UPDATED_RE = re.compile(
    r'更新時間\s*[:：]\s*(\d{2,4})\s*/\s*(\d{1,2})\s*/\s*(\d{1,2})\s+(\d{1,2}):(\d{2})(?::(\d{2}))?')

# 句子分界：空白後緊接「範圍名稱:」（名稱不含數字，避免把 06:00 的冒號當範圍）
STMT_SPLIT_RE = re.compile(r'\s+(?=[^\s:：\d。，,；;]{1,60}[:：])')
COLON_PREFIX_RE = re.compile(r'([^:：\d]{1,60}?)[:：](.+)')
BARE_PREFIX_RE = re.compile(r'([^\d:：，,。；;]{2,40}?)(?=今天|今日|明天|明日|\d{2,4}年)')
PROSE_COUNTY_RE = re.compile(r'(\S{2}[縣市巿])(.+)')

_PW = r'(?:上午|中午|下午|晚上|晚間)'
_HM = r'\d{1,2}(?:[:：]\d{1,2}|[時點](?:\d{1,2}分|半)?)'
_WK = r'(?:上班|辦公)'
_STATUS = '|'.join([
    rf'(?:已達|未達)停止{_WK}?(?:及|、)?(?:停止)?(?:上課)?標準',
    rf'(?:停止|照常){_WK}[、，,]?[^、，,；;]{{1,12}}以下停止上課',
    rf'(?:停止|照常){_WK}[、，,]?(?:停止|照常)上課',
    rf'(?:停止|照常)上課[、，,]?(?:停止|照常){_WK}',
    rf'(?:停止|照常){_WK}及?上課',
    rf'(?:停止|照常){_WK}',
    r'(?:停止|照常)上課',
    r'尚未列入警戒區|未列入警戒區|尚未宣布消息|尚未宣布|尚未公布',
])
CLAUSE_RE = re.compile(
    rf'(?P<date>今天|今日|明天|明日|\d{{2,4}}年\d{{1,2}}月\d{{1,2}}日)?'
    rf'(?:(?P<plist>{_PW}(?:及|、|和){_PW})'
    rf'|(?P<p1>{_PW})?(?P<t1>{_HM})?'
    rf'(?P<tail>以前|以後|前|起|(?:至|到|~|～|－|-)(?P<p2>{_PW})?(?P<t2>{_HM}))?)'
    rf'[，,]?(?P<status>{_STATUS})')
SEP_RE = re.compile(r'[、，,；;]*')
CLOCK_RE = re.compile(r'(\d{1,2})(?:[:：](\d{1,2})|[時點](?:(\d{1,2})分|(半))?)')

_SCHOOL_RE = re.compile(r'(國小|國中|高中|高職|小學|中學|大學|學校|幼兒園|分班|分校|中小學|國中小|學院)$')
_AGENCY_RE = re.compile(r'(公所|政府|機關)$')
_VILLAGE_RE = re.compile(r'(?:\S{2}[縣市])?(?:[^\s、縣市]{1,4}[鄉鎮市區])?[^\s、]{1,4}[村里]')
_TOWN_RE = re.compile(r'(?:\S{2}[縣市])?[^\s、縣市]{1,4}[鄉鎮市區]')


def now_iso():
    return datetime.now(TPE).isoformat(timespec='seconds')


def collapse(text):
    return re.sub(r'\s+', ' ', text or '').strip()


def normalize_county(name):
    """只整理字形（台→臺、巿→市），不套用縣市合併。"""
    return re.sub(r'\s+', '', name or '').replace('台', '臺').replace('巿', '市')


def roc_date(y, m, d):
    y = int(y)
    return date(y + 1911 if y < 1911 else y, int(m), int(d))


def first_date(text):
    m = ROC_DATE_RE.search(text or '')
    if not m:
        return None
    try:
        return roc_date(*m.groups())
    except ValueError:
        return None


def parse_updated_at(text):
    m = UPDATED_RE.search(text or '')
    if not m:
        return None
    y, mo, d, h, mi, s = (int(v) if v else 0 for v in m.groups())
    try:
        return datetime(y + 1911 if y < 1911 else y, mo, d, h, mi, s, tzinfo=TPE).isoformat()
    except ValueError:
        return None


def logical_lines(el):
    """保留 <br>／段落邊界，折疊 HTML 原始碼縮排換行。會修改傳入的節點。"""
    for br in el.find_all('br'):
        br.replace_with(BOUNDARY)
    for tag in el.find_all(BLOCK_TAGS):
        tag.insert_before(BOUNDARY)
        tag.insert_after(BOUNDARY)
    text = collapse(el.get_text())
    return [line.strip() for line in text.split(BOUNDARY) if line.strip()]


def split_statements(line):
    """回傳 [(原文片段, 去空白片段)]；以句號與「範圍:」前綴分句。"""
    out = []
    for piece in line.split('。'):
        for raw in STMT_SPLIT_RE.split(piece):
            raw = raw.strip(' ，,；;、')
            compact = re.sub(r'\s+', '', raw).strip('，,；;、')
            if compact:
                out.append((raw, compact))
    return out


def _part_kind(name):
    if _SCHOOL_RE.search(name):
        return 'school'
    if _AGENCY_RE.search(name):
        return 'agency'
    if _VILLAGE_RE.fullmatch(name):
        return 'village'
    if _TOWN_RE.fullmatch(name):
        return 'town'
    return 'unknown'


def classify_scope(prefix, county_raw):
    """回傳 (scope_type, [範圍名稱])；只在並列名稱皆為鄉鎮或村里時拆開。"""
    if normalize_county(prefix) == normalize_county(county_raw):
        return 'county', ['']
    parts = prefix.split('、')
    kinds = [_part_kind(p) for p in parts]
    if len(parts) == 1:
        return ('institution' if kinds[0] in ('school', 'agency') else kinds[0]), [prefix]
    if all(k == 'town' for k in kinds):
        return 'town', parts
    if all(k == 'village' for k in kinds):
        return 'village', parts
    if all(k == 'school' for k in kinds) or all(k == 'agency' for k in kinds):
        return 'institution', [prefix]
    return 'mixed', [prefix]


def institution_kind(scope_raw):
    """institution 範圍能否確定為學校或機關；無法確定回傳 None（不發布）。"""
    kinds = {_part_kind(p) for p in (scope_raw or '').split('、')}
    return kinds.pop() if len(kinds) == 1 and kinds <= {'school', 'agency'} else None


def _split_scope(compact, county_raw):
    m = COLON_PREFIX_RE.fullmatch(compact)
    if m:
        return m.group(1), m.group(2)
    m = BARE_PREFIX_RE.match(compact)
    if m and classify_scope(m.group(1), county_raw)[0] not in ('unknown', 'mixed'):
        return m.group(1), compact[m.end():]
    return None, compact


def _match_clauses(body):
    clauses, pos = [], 0
    while pos < len(body):
        m = CLAUSE_RE.match(body, pos)
        if not m:
            return None, f'unrecognized_text:{body[pos:pos + 30]}'
        clauses.append(m)
        pos = SEP_RE.match(body, m.end()).end()
    if not clauses:
        return None, 'empty_statement'
    return clauses, None


def _interpret_status(s):
    if re.search(r'警戒|尚未宣布|尚未公布', s):
        return 'unannounced', 'unannounced', ''
    m = re.fullmatch(rf'(已達|未達)停止({_WK})?(?:及|、)?(?:停止)?(上課)?標準', s)
    if m:
        v = 'stop' if m.group(1) == '已達' else 'normal'
        return (v if m.group(2) else 'unknown'), (v if m.group(3) else 'unknown'), ''
    m = re.fullmatch(rf'(停止|照常){_WK}[、，,]?([^、，,；;]{{1,12}}以下)停止上課', s)
    if m:
        return STATUS_WORD[m.group(1)], 'partial', m.group(2)
    m = re.fullmatch(rf'(停止|照常){_WK}及?上課', s)
    if m:
        return STATUS_WORD[m.group(1)], STATUS_WORD[m.group(1)], ''
    work = re.search(rf'(停止|照常){_WK}', s)
    school = re.search(r'(停止|照常)上課', s)
    return (STATUS_WORD[work.group(1)] if work else 'unknown',
            STATUS_WORD[school.group(1)] if school else 'unknown', '')


def _clock(period_word, hm):
    """依上午／中午／下午／晚上換算 24 小時制；缺少上下文時回傳 None。"""
    m = CLOCK_RE.fullmatch(hm)
    h = int(m.group(1))
    mi = 30 if m.group(4) else int(m.group(2) or m.group(3) or 0)
    if period_word in ('下午', '晚上', '晚間'):
        h = h + 12 if h < 12 else h
    elif period_word == '中午':
        if h != 12:
            if h > 3:
                return None
            h += 12
    elif period_word == '上午':
        if h > 12:
            return None
    elif h < 13:
        return None
    if h > 23 or mi > 59:
        return None
    return f'{h:02d}:{mi:02d}'


def _resolve_period(m):
    if m.group('plist'):
        words = re.findall(_PW, m.group('plist'))
        if any(w not in PERIOD_WORD for w in words):
            return None, 'noon_without_time'
        return [(PERIOD_WORD[w], None, None) for w in words], None
    p1, t1, tail = m.group('p1'), m.group('t1'), m.group('tail')
    if t1 is None:
        if tail:
            return None, 'boundary_without_time'
        if p1 is None:
            return [('all_day', None, None)], None
        if p1 not in PERIOD_WORD:
            return None, 'noon_without_time'
        return [(PERIOD_WORD[p1], None, None)], None
    start = _clock(p1, t1)
    if start is None:
        return None, 'time_without_period_context'
    if m.group('t2'):
        end = _clock(m.group('p2') or p1, m.group('t2'))
        return ([('range', start, end)], None) if end else (None, 'time_without_period_context')
    if tail in ('起', '以後'):
        return [('from', start, None)], None
    if tail in ('前', '以前'):
        return [('until', None, start)], None
    return None, 'time_without_boundary'


def _resolve_date(token, base_date, base_basis):
    if token in ('今天', '今日', '明天', '明日'):
        if base_date is None:
            return None, None, 'no_base_date'
        return base_date + timedelta(days=0 if token in ('今天', '今日') else 1), base_basis, None
    try:
        return roc_date(*ROC_DATE_RE.fullmatch(token).groups()), 'explicit_date', None
    except ValueError:
        return None, None, 'invalid_date'


def _unparsed(base, reason):
    return dict(base, effective_date=None, source_date_basis=None, school_scope_raw='',
                work_status='unknown', school_status='unknown', period='unknown',
                start_time=None, end_time=None, parse_status='unparsed', parse_reason=reason)


def parse_statement(raw, compact, county_raw, base_date, base_basis):
    """將單一句子拆成一或多筆紀錄；無法唯一解讀時回傳一筆 unparsed。"""
    prefix, body = _split_scope(compact, county_raw)
    scope_type, names = classify_scope(prefix, county_raw) if prefix else ('county', [''])
    base = {'county_raw': county_raw, 'county_name_normalized': normalize_county(county_raw),
            'scope_type': scope_type, 'scope_raw': prefix if prefix and len(names) > 1 else names[0],
            'raw_text': raw}
    if not county_raw:
        return [_unparsed(base, 'county_not_located')]
    clauses, reason = _match_clauses(body)
    if reason:
        return [_unparsed(base, reason)]
    entries, cur_date, cur_basis = [], None, None
    for m in clauses:
        if m.group('date'):
            cur_date, cur_basis, err = _resolve_date(m.group('date'), base_date, base_basis)
            if err:
                return [_unparsed(base, err)]
        work, school, school_scope = _interpret_status(m.group('status'))
        if work == 'unknown' and school == 'unknown':
            return [_unparsed(base, 'status_target_unclear')]
        eff, basis = cur_date, cur_basis
        if eff is None:
            if work == school == 'unannounced' and base_date:
                eff, basis = base_date, 'page_date_implicit'
            else:
                return [_unparsed(base, 'no_date_token')]
        periods, err = _resolve_period(m)
        if err:
            return [_unparsed(base, err)]
        for name in names:
            for period, start, end in periods:
                entries.append(dict(base, scope_raw=name, effective_date=eff.isoformat(),
                                    source_date_basis=basis, school_scope_raw=school_scope,
                                    work_status=work, school_status=school, period=period,
                                    start_time=start, end_time=end, parse_status='parsed',
                                    parse_reason=''))
    return entries


def _int_attr(value):
    try:
        return max(1, min(int(str(value).strip()), 50))
    except (TypeError, ValueError):
        return 1


def _build_grid(rows):
    """依 rowspan／colspan 的實際 DOM 關係，把每列儲存格放到欄位位置。"""
    grid, carry = [], {}
    for tr in rows:
        cells = {}
        for col, (cell, left) in list(carry.items()):
            cells[col] = cell
            if left <= 1:
                del carry[col]
            else:
                carry[col] = (cell, left - 1)
        col = 0
        for cell in tr.find_all(['td', 'th'], recursive=False):
            while col in cells:
                col += 1
            span, rowspan = _int_attr(cell.get('colspan')), _int_attr(cell.get('rowspan'))
            for k in range(span):
                cells[col + k] = cell
                if rowspan > 1:
                    carry[col + k] = (cell, rowspan - 1)
            col += span
        grid.append(cells)
    return grid


def find_status_table(soup):
    """以表頭「縣市名稱」「是否停止…」定位資料表與欄位，不依賴 id=Table 或年份。"""
    for table in soup.find_all('table'):
        rows = [tr for tr in table.find_all('tr') if tr.find_parent('table') is table]
        grid = _build_grid(rows)
        for i, cells in enumerate(grid):
            county_col = status_col = None
            for col in sorted(cells):
                text = normalize_county(cells[col].get_text())
                if county_col is None and '縣市名稱' in text:
                    county_col = col
                if status_col is None and '是否停止' in text:
                    status_col = col
            if county_col is not None and status_col is not None \
                    and cells[county_col] is not cells[status_col]:
                return table, grid, i, county_col, status_col
    return None


def guess_language(text):
    if re.search(r'停止上班|停止辦公|照常上班|照常辦公|停止上課|照常上課|縣市名稱|縣巿名稱', text):
        return 'zh'
    if re.search(r'(?i)work|class|office|county|city', text):
        return 'en'
    return 'unknown'


def _number(entries, doc_id, row_index, statement_index):
    for k, e in enumerate(entries, 1):
        e.update(row_index=row_index, statement_index=statement_index,
                 record_id=f'{doc_id}:{row_index}:{statement_index}:{k}')
    return entries


def parse_status_page(html_text, doc_id, fallback_date, header_basis, encoding):
    """解析中文附件或即時頁（新版 table#Table／舊版 UTF-8／Big5 table）。"""
    soup = BeautifulSoup(html_text, 'html.parser')
    page_text = collapse(soup.get_text(' '))
    result = {'layout': 'unknown', 'source_page_date': None, 'source_date_basis': None,
              'source_updated_at': parse_updated_at(page_text), 'page_state': 'unknown',
              'records': [], 'excluded': [], 'errors': []}
    found = find_status_table(soup)
    if not found:
        result['errors'].append('status_table_not_found')
        return result
    table, grid, header_index, county_col, status_col = found
    if table.get('id') == 'Table':
        result['layout'] = 'table#Table'
    else:
        result['layout'] = 'legacy_table_big5' if encoding in ('big5', 'cp950') else 'legacy_table_utf8'

    header_date = first_date(page_text)
    if header_date:
        base_date, base_basis = header_date, header_basis
    else:
        base_date, base_basis = fallback_date, ('notice_title' if fallback_date else None)
    result['source_page_date'] = base_date.isoformat() if base_date else None
    result['source_date_basis'] = base_basis
    date_conflict = bool(header_date and fallback_date and header_date != fallback_date)

    data_rows, no_messages = 0, False
    for row_index, cells in enumerate(grid[header_index + 1:], 1):
        county_cell, status_cell = cells.get(county_col), cells.get(status_col)
        if county_cell is None or status_cell is None or county_cell is status_cell:
            unique = {id(c): c for c in cells.values()}.values()
            text = collapse(' '.join(c.get_text(' ') for c in unique))
            if '無停班停課訊息' in text:
                no_messages = True
            elif text:
                result['excluded'].append({'row_index': row_index, 'reason': 'non_data_row',
                                           'text': text[:300]})
            continue
        county_raw = collapse(county_cell.get_text())
        if normalize_county(county_raw) == '縣市名稱':
            continue
        data_rows += 1
        statements = [s for line in logical_lines(status_cell) for s in split_statements(line)]
        if not statements:
            result['records'] += _number([_unparsed(
                {'county_raw': county_raw, 'county_name_normalized': normalize_county(county_raw),
                 'scope_type': 'unknown', 'scope_raw': '', 'raw_text': ''}, 'empty_status_cell')],
                doc_id, row_index, 1)
        for statement_index, (raw, compact) in enumerate(statements, 1):
            entries = parse_statement(raw, compact, county_raw, base_date, base_basis)
            result['records'] += _number(entries, doc_id, row_index, statement_index)

    if date_conflict:
        for r in result['records']:
            if r['parse_status'] == 'parsed':
                r['parse_status'], r['parse_reason'] = 'conflict', 'header_date_differs_from_notice_title'
    if data_rows:
        result['page_state'] = 'announcements'
    elif no_messages:
        result['page_state'] = 'no_messages'
    else:
        result['errors'].append('no_data_rows')
    return result


def parse_prose(body_html, doc_id, title_date):
    """無附件、狀態寫在公告正文；縣市取自句首，今天／明天以標題事件日為基準。"""
    soup = BeautifulSoup(body_html, 'html.parser')
    records = []
    for row_index, line in enumerate(logical_lines(soup), 1):
        for statement_index, (raw, compact) in enumerate(split_statements(line), 1):
            m = PROSE_COUNTY_RE.fullmatch(compact)
            if m:
                entries = parse_statement(raw, m.group(2), m.group(1), title_date, 'notice_title')
            else:
                entries = parse_statement(raw, compact, '', title_date, 'notice_title')
            records += _number(entries, doc_id, row_index, statement_index)
    return {'layout': 'notice_body', 'records': records,
            'source_page_date': title_date.isoformat() if title_date else None,
            'source_date_basis': 'notice_title' if title_date else None}


def scope_key(r):
    return (r['effective_date'], r['county_name_normalized'], r['scope_type'], r['scope_raw'],
            r['school_scope_raw'], r['period'], r['start_time'], r['end_time'])


def mark_conflicts(records):
    """同日／同範圍／同時段卻有不同狀態時兩者都標 conflict，不任選其一。"""
    statuses = defaultdict(set)
    for r in records:
        if r['parse_status'] == 'parsed':
            statuses[scope_key(r)].add((r['work_status'], r['school_status']))
    for r in records:
        if r['parse_status'] == 'parsed' and len(statuses[scope_key(r)]) > 1:
            r['parse_status'], r['parse_reason'] = 'conflict', 'conflicting_statuses_same_scope'
