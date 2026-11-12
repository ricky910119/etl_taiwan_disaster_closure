"""乾淨 11 欄資料：共享磁碟的 disaster_closure.csv 與可選 PostgreSQL 發布共用同一投影與去重。

PostgreSQL 僅由 `main.py publish` 明確觸發；history／live／reparse 不寫庫。只 INSERT、
不 UPDATE／DELETE，失敗整批回滾。連線字串由環境變數提供，schema 由 --schema 明確指定。
"""
import csv
import io
import os
from collections import Counter, defaultdict
from datetime import date, datetime, time

import parse
import storage

TABLE = 'disaster_closure'
COLUMNS = ('date', 'city', 'scope_type', 'scope_name', 'school_scope', 'work_status',
           'school_status', 'period', 'start_time', 'end_time', 'first_seen_at')
KEY = (0, 1, 2, 3, 4, 7, 8, 9)  # 同一日／縣市／範圍／學制／時段
WORK = {'stop', 'normal', 'unannounced', 'unknown'}
SCHOOL = WORK | {'partial'}
PERIODS = {'all_day', 'morning', 'afternoon', 'evening', 'from', 'until', 'range'}


def to_row(rec):
    """records.csv 一列 → 正式 11 欄；不符合發布條件時回傳 (None, 原因)。"""
    if rec['parse_status'] != 'parsed':
        return None, f'parse_status_{rec["parse_status"]}'
    if not rec['effective_date']:
        return None, 'missing_date'
    if not rec['county_name_normalized']:
        return None, 'missing_city'
    scope_type, scope_name = rec['scope_type'], rec['scope_raw'] or None
    if scope_type == 'county':
        scope_name = None
    elif scope_type == 'institution':
        scope_type = parse.institution_kind(scope_name)
        if scope_type is None:
            return None, 'institution_not_school_or_agency'
    elif scope_type not in ('town', 'village'):
        return None, f'scope_type_{scope_type}'
    if scope_type != 'county' and not scope_name:
        return None, 'missing_scope_name'
    period, start, end = rec['period'], rec['start_time'] or None, rec['end_time'] or None
    if period not in PERIODS:
        return None, 'period_unknown'
    if (period == 'from' and not start) or (period == 'until' and not end) \
            or (period == 'range' and not (start and end)):
        return None, 'period_time_missing'
    if rec['work_status'] not in WORK or rec['school_status'] not in SCHOOL:
        return None, 'status_invalid'
    first_seen = rec['first_seen_at'] or None
    return (date.fromisoformat(rec['effective_date']), rec['county_name_normalized'], scope_type,
            scope_name, rec['school_scope_raw'] or None, rec['work_status'], rec['school_status'],
            period, time.fromisoformat(start) if start else None,
            time.fromisoformat(end) if end else None,
            datetime.fromisoformat(first_seen) if first_seen else None), None


def key_of(row):
    return tuple(row[i] for i in KEY)


def select_rows(records):
    """投影＋過濾＋批次內去重；同一版本內狀態互斥的列全部排除。"""
    excluded, unique = Counter(), {}
    for rec in records:
        row, reason = to_row(rec)
        if row is None:
            excluded[reason] += 1
        elif row in unique:
            excluded['duplicate_in_batch'] += 1
        else:
            unique[row] = True
    statuses = defaultdict(set)
    for row in unique:
        statuses[(key_of(row), row[10])].add((row[5], row[6]))
    rows = []
    for row in unique:
        if len(statuses[(key_of(row), row[10])]) > 1:
            excluded['conflict_in_batch'] += 1
        else:
            rows.append(row)
    return rows, excluded


def merge(existing_rows, rows):
    """PostgreSQL 與乾淨 CSV 共用的去重規則；只回傳要新增的列，不改既有列。"""
    existing = defaultdict(list)
    for r in existing_rows:
        existing[key_of(r)].append((r[5], r[6], r[10]))
    skipped, to_insert = Counter(), []
    for row in rows:
        seen = existing[key_of(row)]
        version = (row[5], row[6], row[10])
        if version in seen:
            skipped['already_present'] += 1
        elif row[10] is None and seen:
            # 歷史回補不覆寫、也不並列於既有（含即時觀測）版本
            same = any((s[0], s[1]) == (row[5], row[6]) for s in seen)
            skipped['retrospective_scope_present' if same else 'conflicts_existing'] += 1
        elif any(s[2] is not None and (s[0], s[1]) == (row[5], row[6]) for s in seen):
            skipped['same_status_already_observed'] += 1
        else:
            to_insert.append(row)
            seen.append(version)
    return to_insert, skipped


def _cell(value):
    if value is None:
        return ''
    if isinstance(value, time):
        return value.strftime('%H:%M')
    return value.isoformat() if isinstance(value, (date, datetime)) else value


def _typed(rec):
    def opt(v, parse_fn):
        return parse_fn(v) if v else None
    return (date.fromisoformat(rec['date']), rec['city'], rec['scope_type'], rec['scope_name'] or None,
            rec['school_scope'] or None, rec['work_status'], rec['school_status'], rec['period'],
            opt(rec['start_time'], time.fromisoformat), opt(rec['end_time'], time.fromisoformat),
            opt(rec['first_seen_at'], datetime.fromisoformat))


def update_clean_csv(path, records):
    """把本次 run 的乾淨列併入共享磁碟上唯一的 disaster_closure.csv（同目錄暫存後替換）。"""
    rows, excluded = select_rows(records)
    existing = []
    if os.path.exists(path):
        with open(path, encoding='utf-8-sig', newline='') as f:
            existing = [_typed(r) for r in csv.DictReader(f)]
    to_insert, skipped = merge(existing, rows)
    if to_insert or not os.path.exists(path):
        merged = sorted(existing + to_insert, key=lambda r: tuple(_cell(v) for v in r))
        buf = io.StringIO(newline='')
        writer = csv.writer(buf)
        writer.writerow(COLUMNS)
        writer.writerows([_cell(v) for v in r] for r in merged)
        storage.write_bytes_atomic(path, buf.getvalue().encode('utf-8-sig'))
    return {'inserted': len(to_insert), 'total': len(existing) + len(to_insert),
            'excluded': dict(excluded), 'skipped': dict(skipped)}


def write_rows(dsn, schema, rows):
    """單一交易：鎖表 → 讀既有列 → 只插入新版本；例外時 psycopg 自動回滾。"""
    import psycopg  # 只有明確發布時才需要 driver
    from psycopg import sql

    table = sql.Identifier(schema, TABLE)
    cols = sql.SQL(', ').join(sql.Identifier(c) for c in COLUMNS)
    with psycopg.connect(dsn) as conn, conn.cursor() as cur:
        cur.execute(sql.SQL('LOCK TABLE {} IN SHARE ROW EXCLUSIVE MODE').format(table))
        existing = []
        if rows:
            cur.execute(sql.SQL('SELECT {} FROM {} WHERE date BETWEEN %s AND %s').format(cols, table),
                        (min(r[0] for r in rows), max(r[0] for r in rows)))
            existing = cur.fetchall()
        to_insert, skipped = merge(existing, rows)
        if to_insert:
            placeholders = sql.SQL(', ').join(sql.Placeholder() for _ in COLUMNS)
            cur.executemany(sql.SQL('INSERT INTO {} ({}) VALUES ({})').format(table, cols, placeholders),
                            to_insert)
    return len(to_insert), skipped


def run(args):
    run_dir = os.path.abspath(args.run_dir)
    snapshot = storage.load_json(os.path.join(run_dir, 'snapshot.json'))
    if snapshot is None:
        print(f'ERROR publish: 找不到 {run_dir}\\snapshot.json')
        return 1
    if snapshot['collection_status'] != 'ok':
        print(f'ERROR publish: run collection_status={snapshot["collection_status"]}，不發布')
        return 1
    dsn = os.environ.get(args.dsn_env)
    if not dsn:
        print(f'ERROR publish: 環境變數 {args.dsn_env} 未設定 PostgreSQL 連線字串')
        return 1
    with open(os.path.join(run_dir, 'records.csv'), encoding='utf-8-sig', newline='') as f:
        records = list(csv.DictReader(f))
    rows, excluded = select_rows(records)
    summary = {'published_at': parse.now_iso(), 'snapshot_id': snapshot['snapshot_id'],
               'run_dir': run_dir, 'schema': args.schema, 'table': TABLE,
               'input_records': len(records), 'eligible_rows': len(rows),
               'excluded': dict(excluded), 'inserted': 0, 'skipped': {}, 'error': None}
    code = 0
    try:
        summary['inserted'], skipped = write_rows(dsn, args.schema, rows)
        summary['skipped'] = dict(skipped)
    except Exception as e:  # driver／連線／SQL 錯誤：交易已回滾
        summary['error'] = f'{type(e).__name__}: {e}'
        code = 1
    log_dir = os.path.join(os.path.dirname(os.path.dirname(run_dir)), 'publish_logs')
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, f'{storage.new_snapshot_id()}_{snapshot["snapshot_id"]}.json')
    storage.write_json_atomic(log_path, summary)
    for k in ('input_records', 'eligible_rows', 'excluded', 'inserted', 'skipped', 'error'):
        print(f'{k}: {summary[k]}')
    print(f'summary: {log_path}')
    return code
