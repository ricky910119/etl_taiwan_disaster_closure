"""HTTP bytes 擷取、嚴格解碼、登入頁偵測，以及官方清單／公告頁的結構解析。"""
import http.client
import re
import socket
import time
import urllib.error
import urllib.request
from urllib.parse import urljoin

from bs4 import BeautifulSoup

import parse

BASE_URL = 'https://www.dgpa.gov.tw/'
LIST_URL = 'https://www.dgpa.gov.tw/informationlist?uid=374'
LIVE_URL = 'https://www.dgpa.gov.tw/typh/daily/nds.html'
USER_AGENT = 'etl_taiwan_disaster_closure/1.0 (+https://www.dgpa.gov.tw/typh/daily/nds.html)'

_META_CHARSET_RE = re.compile(rb'<meta[^>]+charset\s*=\s*["\']?\s*([A-Za-z0-9_-]+)', re.I)
_HEADER_CHARSET_RE = re.compile(r'charset\s*=\s*["\']?([A-Za-z0-9_-]+)', re.I)
_BIG5_NAMES = {'big5', 'big5-hkscs', 'cp950', 'ms950', 'x-x-big5'}


def http_get(url, timeout, retries, backoff_seconds):
    """有限重試與指數退避；成功時回傳完整 bytes 與 HTTP metadata，失敗時保留原因。"""
    error, status = None, None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read()
                length = resp.headers.get('Content-Length')
                if length and length.isdigit() and int(length) != len(body):
                    raise http.client.IncompleteRead(body, int(length) - len(body))
                return {'ok': True, 'url': url, 'final_url': resp.geturl(), 'http_status': resp.status,
                        'headers': dict(resp.headers.items()),
                        'content_type': resp.headers.get('Content-Type'), 'body': body,
                        'fetched_at': parse.now_iso(), 'error': None, 'attempts': attempt + 1}
        except urllib.error.HTTPError as e:
            error, status = f'HTTP {e.code}', e.code
            if e.code < 500 and e.code != 429:
                break
        except (urllib.error.URLError, socket.timeout, TimeoutError, ConnectionError,
                http.client.HTTPException) as e:
            error, status = f'{type(e).__name__}: {e}', None
        if attempt < retries:
            time.sleep(backoff_seconds * (2 ** attempt))
    return {'ok': False, 'url': url, 'http_status': status, 'error': error, 'attempts': attempt + 1}


def _charset_family(name):
    name = (name or '').lower().replace('_', '-')
    if name in _BIG5_NAMES:
        return 'big5'
    return 'utf-8' if name in ('utf-8', 'utf8') else (name or None)


def decode_html(body, content_type):
    """依 BOM／meta／header charset 嚴格解碼；不使用 errors='ignore' 或 replacement。

    回傳 (text, encoding, error)。
    """
    if body.startswith(b'\xef\xbb\xbf'):
        try:
            return body[3:].decode('utf-8'), 'utf-8-sig', None
        except UnicodeDecodeError:
            return None, None, 'bom_utf8_invalid'
    m = _HEADER_CHARSET_RE.search(content_type or '')
    header = _charset_family(m.group(1)) if m else None
    m = _META_CHARSET_RE.search(body[:8192])
    meta = _charset_family(m.group(1).decode('ascii')) if m else None
    if header and meta and header != meta:
        return None, None, f'charset_conflict:{header}/{meta}'
    charset = meta or header
    for enc in {'big5': ['big5', 'cp950'], None: ['utf-8']}.get(charset, [charset]):
        try:
            return body.decode(enc), enc, None
        except (UnicodeDecodeError, LookupError):
            continue
    return None, None, f'strict_decode_failed:{charset or "no_charset_evidence"}'


def looks_like_login(text):
    """HTTP 200 也可能是登入要求（例如 NCDR 舊 RSS），不可當成空資料。"""
    return '請先登入' in text or bool(re.search(r'(?i)<input[^>]+type=["\']?password', text))


def parse_list_page(text):
    """官方歷史清單：總頁數、總筆數與每筆公告；結構不符時拋出 ValueError。"""
    soup = BeautifulSoup(text, 'html.parser')
    page_text = parse.collapse(soup.get_text(' '))
    pages = re.search(r'第\s*\d+\s*/\s*(\d+)\s*頁', page_text)
    total = re.search(r'共\s*(\d+)\s*筆', page_text)
    if '歷次天然災害停止上班上課訊息' not in page_text or not pages or not total:
        raise ValueError('list_page_structure_unexpected')
    items = []
    for a in soup.select('div.news-list a[href]'):
        href = a['href']
        m = re.search(r'pid=(\d+)', href)
        if not m or 'uid=374' not in href:
            continue
        dt, title = a.find('dt'), a.find('p')
        items.append({'pid': m.group(1), 'url': urljoin(BASE_URL, href),
                      'list_date': parse.collapse(dt.get_text()) if dt else None,
                      'title': parse.collapse(title.get_text()) if title else None})
    return {'total_pages': int(pages.group(1)), 'total': int(total.group(1)), 'items': items}


def parse_notice_page(text):
    """公告詳頁：標題、標題事件日、上架日期、全部附件連結與正文 HTML。"""
    soup = BeautifulSoup(text, 'html.parser')
    title_el = soup.select_one('h2.main-title')
    if title_el is None:
        raise ValueError('notice_page_structure_unexpected')
    title = parse.collapse(title_el.get_text())
    info = soup.select_one('#editor .info')
    published = None
    m = re.search(r'公告時間\s*[:：]\s*(\d{2,3})\.(\d{1,2})\.(\d{1,2})',
                  parse.collapse(info.get_text()) if info else '')
    if m:
        try:
            published = parse.roc_date(*m.groups()).isoformat()
        except ValueError:
            published = None
    attachments = [{'name': parse.collapse(a.get_text()), 'url': urljoin(BASE_URL, a['href'])}
                   for a in soup.select('div.download a[href]')]
    body = soup.select_one('p.word_p1')
    return {'title': title, 'title_event_date': parse.first_date(title),
            'archive_published_at': published, 'attachments': attachments,
            'body_html': str(body) if body is not None and parse.collapse(body.get_text()) else None}
