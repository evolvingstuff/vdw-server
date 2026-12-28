"""Read only PDF attachments linked by currently visible VitaminDWiki articles."""

from hashlib import sha256
from html.parser import HTMLParser
from http.client import HTTPException, HTTPSConnection
import json
from pathlib import Path
import re
import subprocess
import sys
from threading import Lock
from time import monotonic
from urllib.parse import urlsplit

from django.core.cache.backends.locmem import LocMemCache

from helper_functions.html_cleanup import repair_display_macros, unwrap_legacy_code_blocks
from pages.article_images import CDN
from pages.legacy_links import repair_imported_references, repair_padded_links

from .queries import ApiError, check_range, page_url, published_page

# The archive also contains legacy PDFs filed under _unknown.
_PDF = re.compile(re.escape(CDN) + r'(?:pdf|_unknown)/([A-Za-z0-9_.-]{1,250}\.(?i:pdf))')
MAX_BYTES = 16 * 1024**2
LIST_SIZE = 40
# Limit both copies of the result (text and structuredContent), including JSON escaping.
CHUNK_BUDGET = 42000
_cache = LocMemCache('vdw_pdf_text', {'TIMEOUT': 3600, 'MAX_ENTRIES': 12})
_reader_lock = Lock()


class _Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.files = {}

    def handle_starttag(self, tag, attrs):
        if tag != 'a':
            return
        href = next((v for k, v in attrs if k == 'href'), None) or ''
        url = href.strip().split('#', 1)[0].split('?', 1)[0]
        match = _PDF.fullmatch(url)
        if match:
            # Stable across reordering or repeated links. Never treat an ID as a URL.
            pdf_id = sha256(url.encode()).hexdigest()[:16]
            self.files[pdf_id] = {'pdf_id': pdf_id, 'filename': match[1], 'url': url}


def _attachments(article):
    body = repair_imported_references(repair_display_macros(repair_padded_links(article.content_html)))
    parser = _Links()
    parser.feed(unwrap_legacy_code_blocks(body))
    parser.close()
    return parser.files


def list_pdfs(article_id, offset=0):
    check_range('offset', offset, 0, 100000)
    article = published_page(article_id, 'content_html')
    files = list(_attachments(article).values())
    result = {
        'id': article.slug, 'article_url': page_url(article.slug), 'total': len(files),
        'offset': offset, 'results': files[offset:offset + LIST_SIZE],
    }
    if offset + LIST_SIZE < len(files):
        result['next_offset'] = offset + LIST_SIZE
    return result


def _download(url):
    # Fixed destination, no redirects, no cookies or credentials. Stream with a hard cap
    # even if the CDN did not send Content-Length.
    if not _PDF.fullmatch(url):
        raise ApiError('Invalid VitaminDWiki PDF attachment.')
    connection = HTTPSConnection(urlsplit(CDN).hostname, timeout=6)
    try:
        deadline = monotonic() + 15
        connection.request('GET', urlsplit(url).path, headers={'Accept': 'application/pdf'})
        with connection.getresponse() as response:
            if response.status != 200:
                raise ApiError(f'PDF unavailable (HTTP {response.status}). Check the original article link.')
            if response.length is not None and response.length > MAX_BYTES:
                raise ApiError('This PDF exceeds the 16 MiB download limit.')
            data = bytearray()
            while chunk := response.read(64 * 1024):
                if monotonic() > deadline:
                    raise ApiError('PDF download timed out. Try again later.')
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise ApiError('This PDF exceeds the 16 MiB download limit.')
            if response.length or not data.startswith(b'%PDF-'):
                raise ApiError('The attachment did not return a complete PDF.')
            return data
    except (OSError, HTTPException) as exc:
        raise ApiError('The PDF could not be downloaded. Try again later.') from exc
    finally:
        connection.close()


def _extract(data):
    try:
        proc = subprocess.run(
            [sys.executable, '-I', '-B', str(Path(__file__).with_name('pdf_reader.py'))],
            input=data, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            env={}, timeout=16, check=True,
        )
        result = json.loads(proc.stdout)
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        raise ApiError('PDF extraction failed or exceeded its resource limits.') from exc
    if 'error' in result:
        raise ApiError(result['error'])
    return result['pages']


def _pages(file):
    key = file['pdf_id']
    pages = _cache.get(key)
    if pages is not None:
        return pages
    # Bound concurrent parsing per Gunicorn worker. Reuse an in-flight reader's result.
    if not _reader_lock.acquire(timeout=5):
        raise ApiError('The PDF reader is busy. Retry this file in a few seconds.')
    try:
        pages = _cache.get(key)
        if pages is None:
            pages = _extract(_download(file['url']))
            _cache.set(key, pages)
        return pages
    finally:
        _reader_lock.release()


def _chunk(pages, page, offset):
    """Prefer complete pages. A long single page can continue at a character offset."""
    check_range('page', page, 1, len(pages))
    check_range('offset', offset, 0, max(0, len(pages[page - 1]) - 1))
    rows = []
    budget = CHUNK_BUDGET
    while page <= len(pages):
        # Look at most one response ahead, even for a multi-megabyte single page.
        text = pages[page - 1][offset:offset + CHUNK_BUDGET]
        cost = len(json.dumps(text)) + 64
        if cost > budget:
            if rows:
                break
            # Fit the longest prefix after JSON escaping, including Unicode.
            end, high = 0, len(text)
            while high - end > 1:
                mid = (end + high) // 2
                if len(json.dumps(text[:mid])) + 64 <= budget:
                    end = mid
                else:
                    high = mid
            rows.append({'page': page, 'text': text[:end]})
            offset += end
            break
        rows.append({'page': page, 'text': text})
        budget -= cost
        page += 1
        offset = 0
    result = {'total_pages': len(pages), 'pages': rows}
    if page <= len(pages):
        result.update(next_page=page, next_offset=offset)
    if any(not row['text'] for row in rows):
        result['warning'] = 'Pages with empty text may contain scans or images. No OCR was performed.'
    return result


def read_pdf(article_id, pdf_id, page=1, offset=0):
    check_range('page', page, 1, 300)
    check_range('offset', offset, 0, 2 * 1024**2)
    article = published_page(article_id, 'content_html')
    file = _attachments(article).get(pdf_id)
    if file is None:
        raise ApiError('No such PDF on this article. Use list_pdfs with the article id first.')
    result = _chunk(_pages(file), page, offset)
    return {'id': article.slug, 'article_url': page_url(article.slug), **file, **result}
