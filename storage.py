"""原始快照、不可變 run、CSV/JSON 與單一 latest_manifest 的檔案發布。"""
import csv
import hashlib
import io
import json
import os
import secrets
from datetime import datetime

import parse

SCHEMA_VERSION = '1'
DEFAULT_OUTPUT_DIR = r'V:\Rserver\Disease_modle_data\disaster_closures'  # 只放乾淨 CSV
DEFAULT_WORK_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')  # 本機追溯檔
CLEAN_CSV_NAME = 'disaster_closure.csv'
CSV_COLUMNS = [
    'schema_version', 'parser_version', 'snapshot_id', 'record_id', 'source_channel',
    'source_notice_id', 'source_document_id', 'row_index', 'statement_index', 'effective_date',
    'source_page_date', 'source_date_basis', 'county_raw', 'county_name_normalized', 'scope_type',
    'scope_raw', 'school_scope_raw', 'work_status', 'school_status', 'period', 'start_time',
    'end_time', 'raw_text', 'parse_status', 'parse_reason', 'source_url', 'fetched_at',
    'source_updated_at', 'archive_published_at', 'first_seen_at', 'availability_basis',
]
LOCK_NAME = '.writer.lock'


class StorageError(Exception):
    pass


def prepare_root(root):
    """上層目錄必須已存在（例如 V: 已掛載）；不可寫時明確失敗，不改存他處。"""
    root = os.path.abspath(root)
    parent = os.path.dirname(root)
    if not os.path.isdir(parent):
        raise StorageError(f'輸出上層目錄不存在：{parent}（共享磁碟可能未掛載）；不會改存其他位置')
    try:
        if not os.path.isdir(root):
            os.mkdir(root)
        probe = os.path.join(root, f'.write_probe_{os.getpid()}')
        with open(probe, 'wb'):
            pass
        os.remove(probe)
    except OSError as e:
        raise StorageError(f'輸出目錄不可寫：{root}：{e}') from e
    return root


def acquire_lock(root):
    """同一 output root 只允許一個 writer；第二個 writer 明確拒絕。"""
    path = os.path.join(root, LOCK_NAME)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as e:
        raise StorageError(f'已有 writer 使用 {root}（{path}）；若確定沒有程序在執行，請手動刪除此檔，'
                           '或改用另一個 --output-dir') from e
    except OSError as e:
        raise StorageError(f'無法建立 writer lock：{path}：{e}') from e
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump({'pid': os.getpid(), 'started_at': parse.now_iso()}, f)
    return path


def release_lock(path):
    try:
        os.remove(path)
    except OSError:
        pass


def write_bytes_atomic(path, data):
    """同目錄暫存檔寫完、flush、fsync 後才換成正式檔名。"""
    tmp = f'{path}.tmp'
    with open(tmp, 'wb') as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def json_bytes(obj):
    return json.dumps(obj, ensure_ascii=False, indent=1).encode('utf-8')


def write_json_atomic(path, obj):
    write_bytes_atomic(path, json_bytes(obj))


def load_json(path):
    if not os.path.exists(path):
        return None
    with open(path, encoding='utf-8') as f:
        return json.load(f)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def records_csv(records):
    buf = io.StringIO(newline='')
    writer = csv.DictWriter(buf, fieldnames=CSV_COLUMNS, extrasaction='ignore')
    writer.writeheader()
    for r in records:
        writer.writerow({k: ('' if r.get(k) is None else r.get(k)) for k in CSV_COLUMNS})
    return buf.getvalue().encode('utf-8-sig')


def new_snapshot_id():
    return f'{datetime.now(parse.TPE):%Y%m%dT%H%M%S}_{secrets.token_hex(3)}'


def create_run_dir(parent_dir, snapshot_id):
    path = os.path.join(parent_dir, snapshot_id)
    os.makedirs(path, exist_ok=False)
    return path


def finalize_run(channel_dir, run_dir, snapshot, records, extra_json=None):
    """寫入帳本、records.csv 與 snapshot.json（各自暫存後換名），回傳 manifest 的 attempt。"""
    for name, obj in (extra_json or {}).items():
        write_json_atomic(os.path.join(run_dir, name), obj)
    csv_data = records_csv(records)
    write_bytes_atomic(os.path.join(run_dir, 'records.csv'), csv_data)
    snap_data = json_bytes(snapshot)
    write_bytes_atomic(os.path.join(run_dir, 'snapshot.json'), snap_data)
    rel = os.path.relpath(run_dir, channel_dir).replace(os.sep, '/')
    keys = ['snapshot_id', 'attempted_at', 'fetched_at', 'collection_status', 'page_state',
            'parse_status', 'row_count', 'unparsed_count', 'conflict_count']
    attempt = {k: snapshot.get(k) for k in keys}
    attempt.update(snapshot_path=f'{rel}/snapshot.json', records_path=f'{rel}/records.csv',
                   snapshot_sha256=sha256(snap_data), records_sha256=sha256(csv_data))
    return attempt


def publish_manifest(channel_dir, attempt):
    """最後替換單一 manifest；失敗或部分解析不刷新 last_success。"""
    path = os.path.join(channel_dir, 'latest_manifest.json')
    old = load_json(path) or {}
    success = attempt['collection_status'] == 'ok' and attempt['parse_status'] == 'complete'
    write_json_atomic(path, {'schema_version': SCHEMA_VERSION, 'attempt': attempt,
                             'last_success': attempt if success else old.get('last_success')})


def save_raw(channel_dir, role, resp, pid=None, page=None, attachment_name=None):
    """以 URL＋內容 hash 識別來源版本；相同版本不重寫，新內容另存新版本。"""
    body = resp['body']
    content_sha = sha256(body)
    owner = pid or (f'p{page}' if page else 'na')
    url_hash = hashlib.sha1(resp['url'].encode('utf-8')).hexdigest()[:10]
    doc_id = f'{role}_{owner}_{url_hash}_{content_sha[:16]}'
    doc_dir = os.path.join(channel_dir, 'raw', doc_id)
    meta_path = os.path.join(doc_dir, 'meta.json')
    existing = load_json(meta_path)
    if existing:
        return existing
    os.makedirs(doc_dir, exist_ok=True)
    write_bytes_atomic(os.path.join(doc_dir, 'source.bin'), body)
    meta = {'source_document_id': doc_id, 'role': role, 'source_notice_id': pid, 'list_page': page,
            'attachment_name': attachment_name, 'url': resp['url'], 'final_url': resp['final_url'],
            'http_status': resp['http_status'], 'content_type': resp['content_type'],
            'headers': resp['headers'], 'content_sha256': content_sha, 'bytes': len(body),
            'fetched_at': resp['fetched_at'], 'raw_path': f'raw/{doc_id}/source.bin'}
    write_json_atomic(meta_path, meta)  # meta 最後寫入，作為該來源保存完成的標記
    return meta


def load_raw_index(channel_dir):
    raw_dir = os.path.join(channel_dir, 'raw')
    if not os.path.isdir(raw_dir):
        return []
    metas = []
    for name in sorted(os.listdir(raw_dir)):
        meta = load_json(os.path.join(raw_dir, name, 'meta.json'))
        if meta:
            metas.append(meta)
    return metas


def read_raw(base_dir, meta):
    with open(os.path.join(base_dir, meta['raw_path']), 'rb') as f:
        data = f.read()
    if sha256(data) != meta['content_sha256']:
        raise StorageError(f'raw hash mismatch: {meta["raw_path"]}')
    return data
