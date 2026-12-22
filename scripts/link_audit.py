"""Read-only archive audit. Run python -m scripts.link_audit from the project root."""

import argparse
from collections import Counter, defaultdict
from datetime import date
from html import escape, unescape
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import quote, unquote

from helper_functions.html_cleanup import repair_display_macros
from helper_functions.markdown import fix_doi_link_periods
from pages.article_images import CDN, reserve_image_space
from pages.legacy_links import (
    DIRECTORIES, RENAMES, repair_imported_references, repair_padded_links, repair_topic_links,
)

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'docs/audience'
SITE = 'https://vitamindwiki.com'
REF = re.compile(r"""<(a|img)\s[^<>]*?\b(href|src)=(["'])(.*?)\3""", re.I)
ARTICLE = re.compile(r'/(?:pages|posts)/([\w-]+)/?')
TAG = re.compile(r'/tags/([\w-]+)/?')
DOI = re.compile(r'https?://(?:dx\.)?doi\.org/(.*)', re.I)
COMMENTS = re.compile(r'<!--.*?(?:-->|$)', re.S)


def references(body):
    for kind, attr, _, value in REF.findall(body):
        if (kind.lower(), attr.lower()) in (('a', 'href'), ('img', 'src')):
            yield kind.lower(), unescape(value).strip()


def scan(conn, inventory=None, checks=None, images=None):
    """Count occurrences by target and source. No requests to arbitrary article URLs."""
    rows = conn.execute("SELECT slug, aliases FROM posts_post WHERE status='published'")
    published = dict(rows)
    known = set(published) | set(DIRECTORIES) | {'recent'}
    known.update(old for old, new in RENAMES.items() if new in published)
    for aliases in published.values():
        for line in (aliases or '').splitlines():
            match = ARTICLE.fullmatch('/' + line.strip().lstrip('/'))
            if match:
                known.add(match[1])
    tags = dict(conn.execute("""
        SELECT t.slug, count(p.id) FROM tags_tag t
        LEFT JOIN posts_post_derived_tags pt ON pt.tag_id = t.id
        LEFT JOIN posts_post p ON p.id = pt.page_id AND p.status = 'published'
        GROUP BY t.slug
    """))
    totals = Counter(articles=len(published))
    findings = defaultdict(lambda: defaultdict(Counter))
    for slug, raw in conn.execute("SELECT slug, content_html FROM posts_post WHERE status='published'"):
        def flag(group, target):
            findings[group][target][slug] += 1

        original = repair_display_macros(repair_padded_links(COMMENTS.sub('', raw or '')))
        body = repair_topic_links(repair_imported_references(original), tags)
        if original != body:
            totals['articles repaired'] += 1
            changes = Counter(references(body)) - Counter(references(original))
            for (_, target), count in changes.items():
                if TAG.fullmatch(target):
                    category = 'topic'
                elif DOI.fullmatch(target):
                    category = 'DOI'
                elif target.startswith(CDN + 'pdf/'):
                    category = 'PDF embed'
                else:
                    category = 'moved file'
                totals[category] += count
                findings['Repaired on display · ' + category][target][slug] += count
        if CDN in body:
            sized = reserve_image_space(body)
            if sized != body:
                totals['articles sized'] += 1
                totals['images sized'] += sized.count(' height="') - body.count(' height="')
        anchors = set(re.findall(r'''\s(?:name|id)=["']([^"']+)["']''', body, re.I)) if '#' in body else set()
        for kind, url in references(fix_doi_link_periods(body)):
            totals['images' if kind == 'img' else 'links'] += 1
            if not url or url == '#':
                continue
            if url.startswith('#'):
                if unquote(url[1:]) not in anchors:
                    flag('Section without a static anchor', url)
                continue
            if url.startswith('file:'):
                flag('Local file reference', url.rsplit('/', 1)[-1])
                continue
            if url.startswith(CDN):
                path = url.split('?', 1)[0].split('#', 1)[0]
                key = unquote(path[len(CDN):])
                image = (images or {}).get(key, {})
                if (checks and checks.get(path, [None])[0] == 404) or image.get('status') == '404':
                    flag('CDN returned 404', path)
                elif inventory is not None and key not in inventory:
                    flag('Absent from attachment inventory', path)
                elif kind == 'img' and path.lower().endswith(('.txt', '.pdf')):
                    flag('Non-image file in image tag', path)
                elif kind == 'img' and image.get('status') == 'unreadable':
                    flag('Unconfirmed image dimensions', path)
                elif kind == 'img' and (image.get('bytes') or 0) > 1_000_000:
                    flag('Images over 1 MB', f"{image['bytes']:,} bytes · {path}")
                continue
            if doi := DOI.fullmatch(url):
                if not re.match(r'10\.\d{4,9}/[^/?#\s]', doi[1]):
                    flag('Incomplete DOI link', url.split('?')[0])
                continue
            path = re.sub(r'^https?://(?:www\.)?vitamindwiki\.com/', '/', url, flags=re.I)
            path = path.split('?', 1)[0].split('#', 1)[0]
            if article := ARTICLE.fullmatch(path):
                if article[1] not in known:
                    flag('Article missing from snapshot', path)
            elif tag := TAG.fullmatch(path):
                if tag[1] not in tags:
                    flag('Topic missing from snapshot', path)
            elif path.startswith('/pages/') and path != '/pages/':
                flag('Nonstandard article address', path)
            elif path.startswith(('"http', '%20http', 'www.', 'http://http.')):
                flag('Malformed external address', path)
    return totals, findings


def report(totals, findings, db_date):
    parts = ['''<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="referrer" content="no-referrer"><title>VitaminDWiki · Link audit</title>
<style>
body{max-width:1080px;margin:auto;padding:20px;background:#f7f7ef;color:#183d38;font:17px/1.55 system-ui}
h1{font:normal 36px Georgia;margin-bottom:4px} a{color:#00594c}
details{margin:14px 0;background:white;border:1px solid #cad9d5;border-radius:9px}
summary{cursor:pointer;font-weight:650;padding:15px}section{border-top:1px solid #ccd9d6;padding:12px 16px;overflow-wrap:anywhere}
small{color:#465c59}code{font-size:15px}</style>
<small>VITAMINDWIKI · PRIVATE TECHNICAL REVIEW</small><h1>Links and media</h1>''',
             f'<p>Local snapshot dated {db_date} · Report generated {date.today()}</p>',
             f'<p>{totals["articles"]:,} published articles · {totals["links"]:,} links · {totals["images"]:,} images</p>',
             f'<p>The current display code repairs references in {totals["articles repaired"]:,} articles '
             f'and adds dimensions to {totals["images sized"]:,} images in {totals["articles sized"]:,} articles.</p>',
             '<p>Check the current article before editing. A missing local target may exist online. '
             'JavaScript can add section IDs. Only entries marked 404 have a recorded failed HTTP check. '
             'External checks focus on imported citations and site attachments. Other publisher links may still fail.</p>',
             '<p>Expand a group to see targets ordered by occurrence count. Source links open the public articles.</p>']
    for name in sorted(findings, key=lambda s: (s.startswith('Repaired'), s)):
        group = findings[name]
        count = sum(sum(src.values()) for src in group.values())
        parts.append(f'<details><summary>{escape(name)} · {len(group):,} targets · {count:,} occurrences</summary>')
        for target, sources in sorted(group.items(), key=lambda row: (-sum(row[1].values()), row[0])):
            parts.append(f'<section><b>{sum(sources.values())} ×</b> <code>{escape(target)}</code><br>')
            for slug in sorted(sources):
                parts.append(f'<a href="{SITE}/pages/{quote(slug, safe="")}/" target="_blank" rel="noopener">'
                             f'{escape(slug.replace("-", " "))}</a><br>')
            parts.append('</section>')
        parts.append('</details>')
    return '\n'.join(parts) + '</html>'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database', type=Path, default=ROOT/'db.sqlite3')
    parser.add_argument('--inventory', type=Path, help='JSON list of public/attachments/ S3 keys')
    parser.add_argument('--checks', type=Path, help='Optional JSON mapping CDN URL to [HTTP status, ...]')
    parser.add_argument('--images', type=Path, help='Optional image-checks.json from scripts/image_sizes.py')
    parser.add_argument('--output', type=Path, default=PRIVATE/'link-audit.html')
    args = parser.parse_args()
    inventory = None
    if args.inventory:
        inventory = {k.removeprefix('public/attachments/') for k in json.loads(args.inventory.read_text())}
    checks = json.loads(args.checks.read_text()) if args.checks else {}
    images = json.loads(args.images.read_text()) if args.images else {}
    with sqlite3.connect(args.database.resolve().as_uri() + '?mode=ro', uri=True) as conn:
        totals, findings = scan(conn, inventory, checks, images)
    args.output.parent.mkdir(exist_ok=True, parents=True)
    args.output.write_text(report(totals, findings, date.fromtimestamp(args.database.stat().st_mtime)), encoding='utf-8')
    print(totals)
    for group, rows in sorted(findings.items()):
        print(group, len(rows), 'targets,', sum(sum(c.values()) for c in rows.values()), 'occurrences')
    print(args.output)


if __name__ == '__main__':
    main()
