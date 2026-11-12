"""人事行政總處天然災害停班停課：history / live / reparse / publish CLI。

退出碼：0=抓取及解析完成；1=網路／認證／儲存／來源結構失敗；2=原文已保存但解析部分未完成或有衝突。
"""
import argparse
import hashlib
import json
import os
import sys
import time
from collections import defaultdict

import fetch
import parse
import publish
import storage


# ---------------------------------------------------------------- 共用

def base_snapshot(snapshot_id, attempted_at, channel, source_url):
    return {'schema_version': storage.SCHEMA_VERSION, 'parser_version': parse.PARSER_VERSION,
            'snapshot_id': snapshot_id, 'attempted_at': attempted_at, 'source_channel': channel,
            'source_url': source_url, 'source_notice_id': None, 'source_document_id': None,
            'fetched_at': None, 'source_page_date': None, 'source_date_basis': None,
            'source_updated_at': None, 'archive_published_at': None,
            'archive_published_precision': 'unknown', 'http_status': None, 'content_type': None,
            'encoding': None, 'content_sha256': None, 'raw_path': None, 'source_documents': [],
            'collection_status': 'ok', 'page_state': 'unknown', 'parse_status': 'failed',
            'records': [], 'row_count': 0, 'unparsed_count': 0, 'conflict_count': 0, 'errors': []}


def fill_records(records, snapshot_id, channel, notice_id, doc, page_date, updated_at,
                 published_at, availability):
    for r in records:
        r.update(schema_version=storage.SCHEMA_VERSION, parser_version=parse.PARSER_VERSION,
                 snapshot_id=snapshot_id, source_channel=channel, source_notice_id=notice_id,
                 source_document_id=doc['source_document_id'], source_page_date=page_date,
                 source_url=doc['url'], fetched_at=doc['fetched_at'], source_updated_at=updated_at,
                 archive_published_at=published_at, first_seen_at=None,
                 availability_basis=availability)
    return records


def finish_counts(snapshot, records, parse_failed, parse_issues):
    snapshot['records'] = records
    snapshot['row_count'] = len(records)
    snapshot['unparsed_count'] = sum(r['parse_status'] == 'unparsed' for r in records)
    snapshot['conflict_count'] = sum(r['parse_status'] == 'conflict' for r in records)
    if parse_failed:
        snapshot['parse_status'] = 'failed'
    elif snapshot['unparsed_count'] or snapshot['conflict_count'] or parse_issues:
        snapshot['parse_status'] = 'partial'
    else:
        snapshot['parse_status'] = 'complete'


def exit_code(snapshot):
    if snapshot['collection_status'] != 'ok':
        return 1
    return 0 if snapshot['parse_status'] == 'complete' else 2


def version_key(r):
    if r['effective_date']:
        fields = [r[k] for k in ('effective_date', 'county_name_normalized', 'scope_type', 'scope_raw',
                                 'school_scope_raw', 'work_status', 'school_status', 'period',
                                 'start_time', 'end_time')]
    else:
        fields = ['unparsed', r['source_page_date'], r['county_raw'], r['raw_text']]
    return json.dumps(fields, ensure_ascii=False)


def assign_first_seen(live_dir, records):
    """first_seen_at = 本系統最早實際取得此語意版本的時間；重抓或重新解析都不往後推。"""
    path = os.path.join(live_dir, 'first_seen_index.json')
    index = storage.load_json(path) or {}
    for r in records:
        key = version_key(r)
        seen = min(t for t in (index.get(key), r['fetched_at']) if t)
        r['first_seen_at'] = index[key] = seen
    storage.write_json_atomic(path, index)


def print_summary(snapshot, location, extra=None):
    keys = ['source_channel', 'source_url', 'snapshot_id', 'fetched_at', 'source_page_date',
            'collection_status', 'page_state', 'parse_status', 'row_count', 'unparsed_count',
            'conflict_count']
    for k in keys:
        print(f'{k}: {snapshot.get(k)}')
    for k, v in (extra or {}).items():
        print(f'{k}: {v}')
    if snapshot['errors']:
        print(f'errors: {snapshot["errors"][:20]}')
    print(f'output: {location}')


def update_clean(args, snapshot, records):
    """把本次乾淨列併入 --output-dir 的 disaster_closure.csv；抓取失敗的 run 不併入。"""
    if snapshot['collection_status'] != 'ok':
        print('clean_csv: skipped (collection_status != ok)')
        return True
    path = os.path.join(args.output_dir, storage.CLEAN_CSV_NAME)
    try:
        s = publish.update_clean_csv(path, records)
    except (OSError, ValueError) as e:
        print(f'ERROR clean_csv: {path}: {e}', file=sys.stderr)
        return False
    print(f'clean_csv: {path} +{s["inserted"]} rows (total {s["total"]}); '
          f'excluded={s["excluded"]} skipped={s["skipped"]}')
    return True


def decode_doc(base_dir, meta):
    """讀取保存的原始 bytes 並嚴格解碼；回傳 (text, encoding, error)。"""
    try:
        body = storage.read_raw(base_dir, meta)
    except (OSError, storage.StorageError) as e:
        return None, None, f'raw_unreadable:{e}'
    text, enc, err = fetch.decode_html(body, meta.get('content_type'))
    if text is not None and fetch.looks_like_login(text):
        return None, enc, 'auth_required'
    return text, enc, err


def doc_entry(meta, role, encoding=None, decode_error=None):
    return {'source_document_id': meta['source_document_id'], 'role': role,
            'source_notice_id': meta.get('source_notice_id'), 'source_url': meta['url'],
            'final_url': meta.get('final_url'), 'attachment_name': meta.get('attachment_name'),
            'fetched_at': meta['fetched_at'], 'http_status': meta.get('http_status'),
            'content_type': meta.get('content_type'), 'encoding': encoding,
            'decode_error': decode_error, 'content_sha256': meta['content_sha256'],
            'raw_path': meta['raw_path'], 'language': None, 'layout': None,
            'source_page_date': None, 'source_date_basis': None, 'source_updated_at': None,
            'archive_published_at': None, 'archive_published_precision': 'unknown',
            'page_state': None, 'errors': [], 'excluded': []}


# ---------------------------------------------------------------- live

def run_live_once(args, root):
    live_dir = os.path.join(root, 'live')
    try:
        os.makedirs(os.path.join(live_dir, 'runs'), exist_ok=True)
        snapshot_id, attempted_at = storage.new_snapshot_id(), parse.now_iso()
        run_dir = storage.create_run_dir(os.path.join(live_dir, 'runs'), snapshot_id)
        snap = base_snapshot(snapshot_id, attempted_at, 'live', fetch.LIVE_URL)
        records = []
        parse_failed, parse_issues = True, 0
        resp = fetch.http_get(fetch.LIVE_URL, args.timeout, args.retries, args.backoff_seconds)
        if not resp['ok']:
            snap.update(collection_status='http_error', http_status=resp['http_status'])
            snap['errors'].append(resp['error'])
        else:
            # 先保存原始 bytes，再解碼／解析；parser 失敗不會讓原文消失
            storage.write_bytes_atomic(os.path.join(run_dir, 'source.bin'), resp['body'])
            content_sha = storage.sha256(resp['body'])
            url_hash = hashlib.sha1(fetch.LIVE_URL.encode('utf-8')).hexdigest()[:10]
            doc = {'source_document_id': f'live_{url_hash}_{content_sha[:16]}', 'url': fetch.LIVE_URL,
                   'final_url': resp['final_url'], 'fetched_at': resp['fetched_at'],
                   'http_status': resp['http_status'], 'content_type': resp['content_type'],
                   'content_sha256': content_sha, 'raw_path': f'runs/{snapshot_id}/source.bin'}
            snap.update(fetched_at=resp['fetched_at'], http_status=resp['http_status'],
                        content_type=resp['content_type'], content_sha256=content_sha,
                        raw_path=doc['raw_path'], source_document_id=doc['source_document_id'])
            text, enc, err = fetch.decode_html(resp['body'], resp['content_type'])
            snap['encoding'] = enc
            if err:
                snap['collection_status'] = 'source_error'
                snap['errors'].append(err)
            elif fetch.looks_like_login(text):
                snap['collection_status'] = 'auth_required'
                snap['errors'].append('login_required_in_http_200')
            else:
                res = parse.parse_status_page(text, doc['source_document_id'], None,
                                              'live_page_header', enc)
                if res['layout'] == 'unknown' or 'Header_YMD' not in text:
                    snap['collection_status'] = 'source_error'
                    snap['errors'].append('unexpected_live_page_structure')
                else:
                    parse_failed = False
                    parse_issues = len(res['errors'])
                    snap['errors'] += res['errors']
                    snap.update(source_page_date=res['source_page_date'],
                                source_date_basis=res['source_date_basis'],
                                source_updated_at=res['source_updated_at'],
                                page_state=res['page_state'])
                    records = fill_records(res['records'], snapshot_id, 'live', None, doc,
                                           res['source_page_date'], res['source_updated_at'],
                                           None, 'observed_live')
                    parse.mark_conflicts(records)
                    assign_first_seen(live_dir, records)
                    snap['excluded'] = res['excluded']
            snap['source_documents'] = [dict(doc, role='live', encoding=enc, decode_error=err,
                                             source_page_date=snap['source_page_date'],
                                             source_updated_at=snap['source_updated_at'])]
        finish_counts(snap, records, parse_failed, parse_issues)
        attempt = storage.finalize_run(live_dir, run_dir, snap, records)
        storage.publish_manifest(live_dir, attempt)
    except OSError as e:
        print(f'ERROR storage_error: {e}（latest_manifest 未更新）', file=sys.stderr)
        return 1
    print_summary(snap, run_dir)
    return exit_code(snap) if update_clean(args, snap, records) else 1


def run_live(args, root):
    if args.once:
        return run_live_once(args, root)
    try:
        while True:
            started = time.monotonic()
            code = run_live_once(args, root)
            print(f'[{parse.now_iso()}] live exit_code={code}; next in {args.interval_seconds}s', flush=True)
            time.sleep(max(0.0, args.interval_seconds - (time.monotonic() - started)))
    except KeyboardInterrupt:
        print('live polling stopped (Ctrl+C)')
        return 0


# ---------------------------------------------------------------- history

def parse_notice(base_dir, snapshot_id, notice):
    """一則公告：全部中文附件（可多份）或正文；回傳 (records, documents, coverage)。"""
    pid = notice['pid']
    coverage = {'pid': pid, 'notice_url': notice['url'], 'errors': list(notice['errors']),
                'source': None, 'documents': []}
    meta = notice['notice_meta']
    if meta is None:
        coverage['errors'].append('notice_not_fetched')
        return [], [], coverage
    text, enc, err = decode_doc(base_dir, meta)
    nd = doc_entry(meta, 'notice', enc, err)
    docs, records = [nd], []
    if err:
        coverage['errors'].append(f'notice_decode:{err}')
        return records, docs, coverage
    try:
        info = fetch.parse_notice_page(text)
    except ValueError as e:
        nd['errors'].append(str(e))
        coverage['errors'].append(str(e))
        return records, docs, coverage
    title_date = info['title_event_date']
    nd.update(archive_published_at=info['archive_published_at'],
              archive_published_precision='date' if info['archive_published_at'] else 'unknown',
              title=info['title'], title_event_date=title_date.isoformat() if title_date else None)
    coverage.update(title=info['title'], title_event_date=nd['title_event_date'],
                    archive_published_at=info['archive_published_at'],
                    listed_attachments=info['attachments'])
    published = info['archive_published_at']
    chinese = 0
    for am in notice['attachment_metas']:
        t, e_enc, e_err = decode_doc(base_dir, am)
        d = doc_entry(am, 'attachment', e_enc, e_err)
        d.update(archive_published_at=published, archive_published_precision=nd['archive_published_precision'])
        docs.append(d)
        if e_err:
            continue
        res = parse.parse_status_page(t, am['source_document_id'], title_date, 'attachment_header', e_enc)
        d.update(layout=res['layout'], source_page_date=res['source_page_date'],
                 source_date_basis=res['source_date_basis'], source_updated_at=res['source_updated_at'],
                 page_state=res['page_state'], excluded=res['excluded'], errors=res['errors'])
        if res['layout'] == 'unknown':
            d['language'] = parse.guess_language(t)
            if d['language'] != 'en':
                d['errors'].append('layout_unknown')
            continue
        d['language'] = 'zh'
        chinese += 1
        records += fill_records(res['records'], snapshot_id, 'archive', pid, am, res['source_page_date'],
                                res['source_updated_at'], published, 'retrospective')
    if chinese:
        coverage['source'] = 'chinese_attachments'
    elif info['body_html']:
        res = parse.parse_prose(info['body_html'], meta['source_document_id'], title_date)
        nd.update(layout=res['layout'], language='zh', source_page_date=res['source_page_date'],
                  source_date_basis=res['source_date_basis'])
        coverage['source'] = 'notice_body'
        records += fill_records(res['records'], snapshot_id, 'archive', pid, meta,
                                res['source_page_date'], None, published, 'retrospective')
    else:
        coverage['errors'].append('no_chinese_source')
    parse.mark_conflicts(records)
    by_doc = defaultdict(lambda: defaultdict(int))
    for r in records:
        by_doc[r['source_document_id']][r['parse_status']] += 1
    for d in docs:
        d['record_counts'] = dict(by_doc.get(d['source_document_id'], {}))
        coverage['documents'].append({k: d.get(k) for k in (
            'source_document_id', 'role', 'attachment_name', 'source_url', 'raw_path', 'encoding',
            'decode_error', 'language', 'layout', 'page_state', 'record_counts', 'errors', 'excluded')})
    return records, docs, coverage


def history_summary(notices, documents, coverage, records):
    attachments = [d for d in documents if d['role'] == 'attachment']
    statements = {}
    for r in records:
        k = (r['source_document_id'], r['row_index'], r['statement_index'])
        statements[k] = 'unparsed' if r['parse_status'] == 'unparsed' or statements.get(k) == 'unparsed' \
            else 'parsed'
    dates = sorted(r['effective_date'] for r in records if r['effective_date'])
    return {
        'unique_notices': len(notices),
        'notice_body_notices': sum(c['source'] == 'notice_body' for c in coverage),
        'candidate_attachments': len(attachments),
        'chinese_attachments': sum(d['language'] == 'zh' for d in attachments),
        'english_attachments': sum(d['language'] == 'en' for d in attachments),
        'attachment_fetch_failures': sum(e.startswith('attachment_fetch_failed')
                                         for n in notices for e in n['errors']),
        'decode_failures': sum(bool(d['decode_error']) for d in documents),
        'layout_unknown': sum('layout_unknown' in d['errors'] for d in documents),
        'parsed_statements': sum(v == 'parsed' for v in statements.values()),
        'unparsed_statements': sum(v == 'unparsed' for v in statements.values()),
        'conflict_records': sum(r['parse_status'] == 'conflict' for r in records),
        'record_count': len(records),
        'effective_date_min': dates[0] if dates else None,
        'effective_date_max': dates[-1] if dates else None,
    }


def write_history_run(history_dir, base_dir, snapshot_id, attempted_at, notices, inventory,
                      collection_status, errors, run_parent):
    snap = base_snapshot(snapshot_id, attempted_at, 'archive', fetch.LIST_URL)
    snap['collection_status'] = collection_status
    snap['errors'] = errors
    records, documents, coverage = [], [], []
    for notice in notices:
        r, d, c = parse_notice(base_dir, snapshot_id, notice)
        records += r
        documents += d
        coverage.append(c)
    snap['source_documents'] = documents
    fetched = [d['fetched_at'] for d in documents if d['fetched_at']]
    snap['fetched_at'] = max(fetched) if fetched else None
    snap['page_state'] = 'announcements' if records else 'unknown'
    summary = history_summary(notices, documents, coverage, records)
    summary['list_pages'] = len(inventory.get('pages', []))
    snap['summary'] = summary
    parse_issues = summary['decode_failures'] + summary['layout_unknown'] + \
        sum('no_chinese_source' in c['errors'] for c in coverage)
    finish_counts(snap, records, not documents, parse_issues)
    run_dir = storage.create_run_dir(run_parent, snapshot_id)
    attempt = storage.finalize_run(history_dir, run_dir, snap, records,
                                   {'inventory.json': inventory, 'coverage.json': coverage})
    return snap, run_dir, attempt


def run_history(args, root):
    history_dir = os.path.join(root, 'history')
    os.makedirs(os.path.join(history_dir, 'runs'), exist_ok=True)
    snapshot_id, attempted_at = storage.new_snapshot_id(), parse.now_iso()
    errors, fetch_log = [], []
    latest_by_url = {}
    for meta in storage.load_raw_index(history_dir):
        old = latest_by_url.get(meta['url'])
        if old is None or meta['fetched_at'] > old['fetched_at']:
            latest_by_url[meta['url']] = meta

    def get(url, role, pid=None, page=None, name=None, reuse=False):
        if reuse and url in latest_by_url:
            fetch_log.append({'url': url, 'role': role, 'pid': pid, 'mode': 'reused_saved_raw',
                              'source_document_id': latest_by_url[url]['source_document_id']})
            return latest_by_url[url]
        resp = fetch.http_get(url, args.timeout, args.retries, args.backoff_seconds)
        time.sleep(args.delay_seconds)
        entry = {'url': url, 'role': role, 'pid': pid, 'mode': 'fetched', 'http_status': resp['http_status'],
                 'attempts': resp['attempts'], 'error': resp['error'], 'fetched_at': resp.get('fetched_at')}
        fetch_log.append(entry)
        if not resp['ok']:
            return None
        meta = dict(storage.save_raw(history_dir, role, resp, pid=pid, page=page, attachment_name=name),
                    fetched_at=resp['fetched_at'])
        entry['source_document_id'] = meta['source_document_id']
        latest_by_url[url] = meta
        return meta

    def page_info(meta):
        text, _, err = decode_doc(history_dir, meta)
        if err:
            raise ValueError(f'list_decode:{err}')
        return fetch.parse_list_page(text)

    def collect_list():
        first = get(fetch.LIST_URL, 'list', page=1)
        if first is None:
            raise ValueError('list_page_1_fetch_failed')
        info = page_info(first)
        pages = [{'page': 1, 'url': fetch.LIST_URL, 'source_document_id': first['source_document_id'],
                  'pids': [i['pid'] for i in info['items']]}]
        items, failed = {i['pid']: i for i in info['items']}, []
        for page in range(2, info['total_pages'] + 1):
            url = f'{fetch.LIST_URL}&page={page}'
            meta = get(url, 'list', page=page)
            try:
                if meta is None:
                    raise ValueError('fetch_failed')
                pinfo = page_info(meta)
            except ValueError as e:
                failed.append(f'list_page_{page}:{e}')
                continue
            pages.append({'page': page, 'url': url, 'source_document_id': meta['source_document_id'],
                          'pids': [i['pid'] for i in pinfo['items']]})
            for i in pinfo['items']:
                items.setdefault(i['pid'], i)
        return {'declared_total': info['total'], 'declared_pages': info['total_pages'],
                'pages': pages, 'items': items, 'failed_pages': failed}

    collection_status = 'ok'
    listing = None
    try:
        for _ in (1, 2):  # 清單在擷取期間改變時重新核對一次
            listing = collect_list()
            complete = not listing['failed_pages'] and len(listing['items']) == listing['declared_total']
            if complete:
                break
        if not complete:
            collection_status = 'source_error'
            errors.append(f'list_incomplete: declared {listing["declared_total"]} notices / '
                          f'{listing["declared_pages"]} pages, got {len(listing["items"])} unique PIDs; '
                          f'failed={listing["failed_pages"]}')
    except ValueError as e:
        collection_status = 'http_error' if 'fetch_failed' in str(e) else 'source_error'
        errors.append(str(e))

    notices = []
    for pid, item in (listing['items'].items() if listing else []):
        notice = {'pid': pid, 'url': item['url'], 'list': item, 'notice_meta': None,
                  'attachment_metas': [], 'errors': []}
        notices.append(notice)
        meta = get(item['url'], 'notice', pid=pid)
        if meta is None:
            notice['errors'].append('notice_fetch_failed')
            continue
        notice['notice_meta'] = meta
        text, _, err = decode_doc(history_dir, meta)
        if err:
            continue  # parse_notice 會記錄解碼錯誤
        try:
            info = fetch.parse_notice_page(text)
        except ValueError:
            continue
        for a in info['attachments']:
            am = get(a['url'], 'attachment', pid=pid, name=a['name'], reuse=not args.refetch_attachments)
            if am is None:
                notice['errors'].append(f'attachment_fetch_failed:{a["url"]}')
            else:
                notice['attachment_metas'].append(am)
    if any(n['errors'] for n in notices) and collection_status == 'ok':
        collection_status = 'http_error'
        errors.append('some notice or attachment downloads failed; see coverage.json')

    inventory = {'mode': 'history_all', 'list_url': fetch.LIST_URL,
                 'declared_total': listing['declared_total'] if listing else None,
                 'declared_pages': listing['declared_pages'] if listing else None,
                 'unique_pids': len(listing['items']) if listing else 0,
                 'pages': listing['pages'] if listing else [],
                 'failed_pages': listing['failed_pages'] if listing else [],
                 'notices': [{'pid': n['pid'], 'url': n['url'], 'list_date': n['list']['list_date'],
                              'list_title': n['list']['title'],
                              'notice_document_id': n['notice_meta']['source_document_id']
                              if n['notice_meta'] else None,
                              'attachment_document_ids': [a['source_document_id'] for a in n['attachment_metas']],
                              'errors': n['errors']} for n in notices],
                 'fetch_log': fetch_log}
    try:
        snap, run_dir, attempt = write_history_run(history_dir, history_dir, snapshot_id, attempted_at,
                                                   notices, inventory, collection_status, errors,
                                                   os.path.join(history_dir, 'runs'))
        storage.publish_manifest(history_dir, attempt)
    except OSError as e:
        print(f'ERROR storage_error: {e}（latest_manifest 未更新）', file=sys.stderr)
        return 1
    print_summary(snap, run_dir, snap['summary'])
    return exit_code(snap) if update_clean(args, snap, snap['records']) else 1


# ---------------------------------------------------------------- reparse

def reparse_history(args, root, input_dir):
    """只讀已保存 raw，以目前 parser 版本建立新的 history run；不重新抓取。"""
    history_dir = os.path.join(root, 'history')
    os.makedirs(os.path.join(history_dir, 'runs'), exist_ok=True)
    metas = storage.load_raw_index(input_dir)
    notice_meta, attachments = {}, defaultdict(list)
    for m in metas:
        pid = m.get('source_notice_id')
        if m['role'] == 'notice' and (pid not in notice_meta or m['fetched_at'] > notice_meta[pid]['fetched_at']):
            notice_meta[pid] = m
        elif m['role'] == 'attachment':
            attachments[pid].append(m)
    notices = [{'pid': pid, 'url': nm['url'], 'notice_meta': nm,
                'attachment_metas': sorted(attachments[pid], key=lambda a: a['fetched_at']), 'errors': []}
               for pid, nm in sorted(notice_meta.items(), key=lambda kv: -int(kv[0]))]
    errors = [f'attachment_without_saved_notice:{pid}' for pid in attachments if pid not in notice_meta]
    inventory = {'mode': 'reparse', 'raw_root': input_dir, 'raw_documents': len(metas),
                 'unique_pids': len(notices), 'pages': [m for m in metas if m['role'] == 'list']}
    snapshot_id, attempted_at = storage.new_snapshot_id(), parse.now_iso()
    snap, run_dir, attempt = write_history_run(history_dir, input_dir, snapshot_id, attempted_at, notices,
                                               inventory, 'ok' if metas else 'source_error',
                                               errors + ([] if metas else ['no_saved_raw']),
                                               os.path.join(history_dir, 'runs'))
    storage.publish_manifest(history_dir, attempt)
    print_summary(snap, run_dir, snap['summary'])
    return exit_code(snap) if update_clean(args, snap, snap['records']) else 1


def reparse_live(args, root, input_dir):
    """重新解析每個已保存 live source.bin；保留原 fetched_at 與已存在的 first_seen_at。

    輸出到 live/reparse/<snapshot_id>/，不更新代表最新觀測的 live/latest_manifest.json。
    """
    live_dir = os.path.join(root, 'live')
    snapshot_id, attempted_at = storage.new_snapshot_id(), parse.now_iso()
    snap = base_snapshot(snapshot_id, attempted_at, 'live', fetch.LIVE_URL)
    records, parse_issues, docs = [], 0, []
    runs_dir = os.path.join(input_dir, 'runs')
    for name in sorted(os.listdir(runs_dir)):
        old = storage.load_json(os.path.join(runs_dir, name, 'snapshot.json'))
        if not old or not old.get('raw_path') or not old.get('content_sha256'):
            continue
        meta = {'source_document_id': old['source_document_id'], 'url': old['source_url'],
                'final_url': None, 'fetched_at': old['fetched_at'], 'http_status': old['http_status'],
                'content_type': old['content_type'], 'content_sha256': old['content_sha256'],
                'raw_path': old['raw_path']}
        text, enc, err = decode_doc(input_dir, meta)
        doc = doc_entry(meta, 'live', enc, err)
        docs.append(doc)
        if err:
            parse_issues += 1
            continue
        res = parse.parse_status_page(text, meta['source_document_id'], None, 'live_page_header', enc)
        doc.update(layout=res['layout'], source_page_date=res['source_page_date'],
                   source_date_basis=res['source_date_basis'], source_updated_at=res['source_updated_at'],
                   page_state=res['page_state'], errors=res['errors'], excluded=res['excluded'])
        parse_issues += len(res['errors'])
        recs = fill_records(res['records'], snapshot_id, 'live', None, meta, res['source_page_date'],
                            res['source_updated_at'], None, 'observed_live')
        parse.mark_conflicts(recs)
        records += recs
    if records:
        assign_first_seen(live_dir, records)
    snap['source_documents'] = docs
    snap['fetched_at'] = max((d['fetched_at'] for d in docs if d['fetched_at']), default=None)
    snap['page_state'] = 'announcements' if records else 'unknown'
    if not docs:
        snap['collection_status'] = 'source_error'
        snap['errors'].append('no_saved_live_raw')
    finish_counts(snap, records, not docs, parse_issues)
    os.makedirs(os.path.join(live_dir, 'reparse'), exist_ok=True)
    run_dir = storage.create_run_dir(os.path.join(live_dir, 'reparse'), snapshot_id)
    storage.finalize_run(live_dir, run_dir, snap, records)
    print_summary(snap, run_dir, {'live_sources': len(docs)})
    return exit_code(snap) if update_clean(args, snap, records) else 1


def run_reparse(args, root):
    input_dir = os.path.abspath(args.input_dir)
    try:
        if os.path.isdir(os.path.join(input_dir, 'raw')):
            return reparse_history(args, root, input_dir)
        if os.path.isdir(os.path.join(input_dir, 'runs')):
            return reparse_live(args, root, input_dir)
    except OSError as e:
        print(f'ERROR storage_error: {e}', file=sys.stderr)
        return 1
    print(f'ERROR reparse: {input_dir} 沒有 raw/（history）或 runs/（live）', file=sys.stderr)
    return 1


# ---------------------------------------------------------------- CLI

def _number(kind, low, high):
    def check(text):
        value = kind(text)
        if not low <= value <= high:
            raise argparse.ArgumentTypeError(f'必須介於 {low} 與 {high}')
        return value
    return check


def build_parser():
    p = argparse.ArgumentParser(description='DGPA 天然災害停班停課擷取與解析')
    sub = p.add_subparsers(dest='command', required=True)
    out = argparse.ArgumentParser(add_help=False)
    out.add_argument('--output-dir', default=storage.DEFAULT_OUTPUT_DIR,
                     help='共享磁碟目錄，只放乾淨的 disaster_closure.csv')
    out.add_argument('--work-dir', default=storage.DEFAULT_WORK_DIR,
                     help='本機追溯檔（raw、run、帳本、manifest、first_seen 索引）')
    net = argparse.ArgumentParser(add_help=False)
    net.add_argument('--timeout', type=_number(float, 1, 300), default=30, help='秒')
    net.add_argument('--retries', type=_number(int, 0, 10), default=3)
    net.add_argument('--backoff-seconds', type=_number(float, 0.1, 120), default=2)
    net.add_argument('--delay-seconds', type=_number(float, 0, 60), default=0.5, help='history 請求間隔')

    live = sub.add_parser('live', parents=[out, net], help='即時中文頁')
    mode = live.add_mutually_exclusive_group(required=True)
    mode.add_argument('--once', action='store_true')
    mode.add_argument('--interval-seconds', type=_number(float, 30, 86400))

    hist = sub.add_parser('history', parents=[out, net], help='官方全部歷史公告回補')
    hist.add_argument('--all', action='store_true', required=True)
    hist.add_argument('--refetch-attachments', action='store_true',
                      help='重新下載已保存過的附件 URL，以偵測同 URL 內容修訂')

    rep = sub.add_parser('reparse', parents=[out], help='只讀已保存原文重新解析')
    rep.add_argument('--input-dir', required=True)

    pub = sub.add_parser('publish', help='明確發布乾淨 11 欄至 PostgreSQL')
    pub.add_argument('--run-dir', required=True)
    pub.add_argument('--schema', required=True)
    pub.add_argument('--dsn-env', default='DISASTER_CLOSURE_PG_DSN')
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == 'publish':
        return publish.run(args)
    try:
        args.output_dir = storage.prepare_root(args.output_dir)
        root = storage.prepare_root(args.work_dir)
        lock = storage.acquire_lock(root)
    except storage.StorageError as e:
        print(f'ERROR storage_error: {e}', file=sys.stderr)
        return 1
    try:
        if args.command == 'live':
            return run_live(args, root)
        if args.command == 'history':
            return run_history(args, root)
        return run_reparse(args, root)
    except KeyboardInterrupt:
        print('interrupted; 未完成的 run 不會發布 manifest', file=sys.stderr)
        return 1
    finally:
        storage.release_lock(lock)


if __name__ == '__main__':
    sys.exit(main())
