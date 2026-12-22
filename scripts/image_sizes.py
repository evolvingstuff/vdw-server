"""Measure headers of published VitaminDWiki CDN images offline from Django requests."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import html
from io import BytesIO
import json
from pathlib import Path
import re
import sqlite3
from threading import local
import time

from PIL import Image
import requests

ROOT = Path(__file__).resolve().parents[1]
CDN = 'https://d378j1rmrlek7x.cloudfront.net/attachments/'
DATA = ROOT / 'pages' / 'image_sizes.json'
CACHE = ROOT / 'docs/audience/image-checks.json'
SESSION = local()


def image_paths(db):
    counts = Counter()
    with sqlite3.connect(db.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        for body, in conn.execute("SELECT content_html FROM posts_post WHERE status='published'"):
            body = re.sub(r'<!--.*?(?:-->|$)', '', body, flags=re.S)
            for path in re.findall(r'<img\b[^<>]*?\ssrc="' + re.escape(CDN) + r'([^"]+)"', body):
                path = html.unescape(path)
                if (not re.search(r'[?#\\\x00-\x1f]', path) and '..' not in path.split('/')
                        and path.startswith(('jpg/', 'png/', 'PNG/', 'gif/', 'webp/'))):
                    counts[path] += 1
    return [key for key, count in counts.most_common()]


def dimensions(header):
    # Pillow's WebP decoder requires the complete file. Read the primary frame header.
    if header.startswith(b'RIFF') and header[8:12] == b'WEBP' and len(header) >= 30:
        kind = header[12:16]
        if kind == b'VP8X':
            return tuple(1 + int.from_bytes(header[i:i+3], 'little') for i in (24, 27))
        if kind == b'VP8L' and header[20] == 47:
            bits = int.from_bytes(header[21:25], 'little')
            return (bits & 16383) + 1, ((bits >> 14) & 16383) + 1
        if kind == b'VP8 ' and header[23:26] == b'\x9d\x01\x2a':
            return tuple(int.from_bytes(header[i:i+2], 'little') & 16383 for i in (26, 28))
        return None
    with Image.open(BytesIO(header), formats=('JPEG', 'PNG', 'GIF')) as image:
        if image.format == 'JPEG' and image.getexif().get(274) in (5, 6, 7, 8):
            return image.height, image.width
        return image.size


def measure(path):
    if not hasattr(SESSION, 'http'):
        SESSION.http = requests.Session()
    for limit in (4096, 65536):
        try:
            with SESSION.http.get(CDN + path, stream=True, allow_redirects=False, timeout=(4, 10),
                                  headers={'Range': f'bytes=0-{limit-1}', 'Accept-Encoding': 'identity'}) as response:
                if response.status_code not in (200, 206):
                    return dict(status=str(response.status_code))
                header = next(response.iter_content(limit), b'')
                size = response.headers.get('Content-Range', '').split('/')[-1] or response.headers.get('Content-Length')
                try:
                    pair = dimensions(header)
                except (ValueError, OSError, SyntaxError, Image.DecompressionBombError):
                    pair = None
                if pair and all(0 < n <= 50000 for n in pair):
                    return dict(status='ok', dimensions=pair, bytes=int(size) if size and size.isdigit() else None)
                if len(header) < limit:
                    break
        except (requests.RequestException, OSError) as error:
            return dict(status=type(error).__name__)
    return dict(status='unreadable')


def save(path, data):
    path.parent.mkdir(exist_ok=True, parents=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True, indent=None) + '\n')
    tmp.replace(path)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT / 'db.sqlite3')
    parser.add_argument('--fetch', action='store_true', help='Probe missing images on the public CDN')
    parser.add_argument('--limit', type=int, default=0, help='Cap new requests by image count')
    args = parser.parse_args()
    paths = image_paths(args.database)
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    sizes = json.loads(DATA.read_text()) if DATA.exists() else {}
    todo = [key for key in paths if key not in sizes and cache.get(key, {}).get('status') != 'ok']
    if args.fetch:
        todo = todo[:args.limit or None]
        print(f'Checking {len(todo)} of {len(paths)} images', flush=True)
        with ThreadPoolExecutor(max_workers=6) as pool:
            for start in range(0, len(todo), 100):
                group = todo[start:start+100]
                cache.update(zip(group, pool.map(measure, group)))
                save(CACHE, cache)
                print(start + len(group), Counter(v['status'] for v in cache.values()), flush=True)
                if any(cache[k]['status'] in ('429', '503') for k in group):
                    print('CDN busy. Resume later.')
                    break
                time.sleep(0.25)
    sizes.update({p: cache[p]['dimensions'] for p in paths if cache.get(p, {}).get('status') == 'ok'})
    if sizes:
        lines = [f'  {json.dumps(k)}: {json.dumps(v)}' for k, v in sorted(sizes.items())]
        DATA.write_text('{\n' + ',\n'.join(lines) + '\n}\n')
    print(f'{len(set(paths) & sizes.keys())} of {len(paths)} unique image sizes available')


if __name__ == '__main__':
    main()
