"""Reserve chart space on first layout without fetching assets during a request."""
from functools import lru_cache
from hashlib import sha256
from html import escape, unescape
import json
from pathlib import Path
import re

CDN = 'https://d378j1rmrlek7x.cloudfront.net/attachments/'
IMAGES = Path(__file__).parent / 'static/pages/images'
_IMAGE = re.compile(r'<img\s(?:[^"\'<>]|"[^"]*"|\'[^\']*\')*>', re.I)
_ATTR = re.compile(r'''\s([^\s=/>]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)''')


@lru_cache(maxsize=1)
def image_sizes():
    return json.loads(Path(__file__).with_name('image_sizes.json').read_text(encoding='utf-8'))


def variant_id(key):
    width, height = image_sizes()[key]
    return sha256(f'{key}:{width}x{height}'.encode()).hexdigest()[:24]


@lru_cache(maxsize=1)
def available_variants():
    """Index packaged files once. No speculative CDN requests or per-image disk checks."""
    variants = {}
    for path in (IMAGES / 'responsive').glob('*'):
        match = re.fullmatch(r'([a-f0-9]{24})-([1-9]\d{2,3})-[a-f0-9]{16}\.(jpg|png|webp)', path.name)
        if match and path.is_file():
            sizes = variants.setdefault(match[1], {})
            width = int(match[2])
            # Ambiguous versions are safer to skip than to choose by directory order.
            sizes[width] = None if width in sizes else path.name
    return variants


def responsive_attrs(src, width, display_width):
    if not available_variants() or re.search(r'[\s,?#]', src):
        return ''
    copies = available_variants().get(variant_id(src[len(CDN):]), {})
    choices = [f'/static/pages/images/responsive/{name} {w}w'
               for w, name in sorted(copies.items()) if name and w < width]
    if not choices:
        return ''
    choices.append(f'{escape(src, quote=True)} {width}w')
    limit = min(760, display_width)
    return (f' data-vdw-responsive srcset="{", ".join(choices)}"'
            f' sizes="(max-width: 768px) min(92vw, {display_width}px), {limit}px"')


def reserve_image_space(body):
    if CDN not in body:
        return body

    def size(match):
        tag = match[0]
        attrs = {name.lower(): unescape(value.strip('"\'')) for name, value in _ATTR.findall(tag)}
        src = attrs.get('src', '')
        if not src.startswith(CDN) or 'height' in attrs or 'srcset' in attrs:
            return tag
        dimensions = image_sizes().get(src[len(CDN):])
        if not dimensions:
            return tag
        width, height = dimensions
        if 'width' in attrs:
            # Respect the author's width. CSS height:auto scales the image on phones.
            if not re.fullmatch(r'[1-9][0-9]{0,4}', attrs['width']):
                return tag
            height = max(1, round(int(attrs['width']) * height / width))
            extra = f' height="{height}"'
        else:
            extra = f' width="{width}" height="{height}"'
        if 'sizes' not in attrs and 'style' not in attrs:
            extra += responsive_attrs(src, width, int(attrs.get('width', width)))
        return tag[:4] + extra + tag[4:]

    return _IMAGE.sub(size, body)
