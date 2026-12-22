"""Reserve chart space on first layout without fetching assets during a request."""
from functools import lru_cache
from html import unescape
import json
from pathlib import Path
import re

CDN = 'https://d378j1rmrlek7x.cloudfront.net/attachments/'
_IMAGE = re.compile(r'<img\s(?:[^"\'<>]|"[^"]*"|\'[^\']*\')*>', re.I)
_ATTR = re.compile(r'''\s([^\s=/>]+)\s*=\s*("[^"]*"|'[^']*'|[^\s>]+)''')


@lru_cache(maxsize=1)
def image_sizes():
    return json.loads(Path(__file__).with_name('image_sizes.json').read_text(encoding='utf-8'))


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
        return tag[:4] + extra + tag[4:]

    return _IMAGE.sub(size, body)
