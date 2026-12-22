"""Check a read-only local VitaminDWiki snapshot. Run python -m scripts.seo_report."""

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.robotparser import RobotFileParser
from xml.etree import ElementTree
from zipfile import BadZipFile

from django.template import Context, Engine

from scripts.search_report import load_export
from scripts.site_check import Page, ROOT, SEARCH_JS, SITE, archive_sample

RECENT = '/pages/recent/'
ARTICLE = re.compile(r'/pages/[a-zA-Z0-9_-]+/')


class Head(Page):
    """Ignore title and metadata-like markup inside imported article bodies."""

    def __init__(self, text):
        self.robots = []
        self.structured = []
        self.in_json = False
        self.descriptions = []
        super().__init__(re.split(r'</head\s*>', text, maxsplit=1, flags=re.I)[0])

    def handle_starttag(self, tag, attrs):
        a = {key: value or '' for key, value in attrs}
        if tag == 'meta':
            name = a.get('name', '').lower()
            if name in ('robots', 'googlebot'):
                self.robots.append(a.get('content', ''))
            if name == 'description':
                self.descriptions.append(a.get('content', '').strip())
            self.meta[a.get('property', '').lower()] = a.get('content', '')
        if tag == 'link' and 'canonical' in a.get('rel', '').lower().split():
            self.canonicals.append(a.get('href', ''))
            return
        if tag == 'script' and a.get('type', '').lower() == 'application/ld+json':
            self.in_json = True
            self.structured.append('')
        super().handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == 'script':
            self.in_json = False
        super().handle_endtag(tag)

    def handle_data(self, data):
        if self.in_json:
            self.structured[-1] += data
        super().handle_data(data)


def inspect_page(path, html, headers):
    head, page = Head(html), Page(html)
    errors, warnings = [], []
    url = SITE + path
    if len(head.titles) > 1:
        errors.append('Duplicate title elements')
    elif not head.titles or not head.titles[0].strip():
        errors.append('Missing or empty title')
    if len(head.canonicals) > 1:
        errors.append('Duplicate canonical URLs')
    elif not head.canonicals or not head.canonicals[0]:
        errors.append('Missing canonical URL')
    elif head.canonicals[0] != url:
        errors.append(f'Incorrect canonical URL, expected {url}')
    directives = head.robots + [headers.get('X-Robots-Tag', '')]
    if any(re.search(r'\b(noindex|none)\b', value, re.I) for value in directives):
        errors.append('Indexing excluded by robots directive')
    if not page.search or not any(src.partition('?')[0] == SEARCH_JS for src in head.scripts):
        errors.append('Missing search input or script')
    if page.headings != 1:
        warnings.append(f'Found {page.headings} first-level headings')
    if path != RECENT:
        if len(head.descriptions) > 1:
            warnings.append('Duplicate meta descriptions')
        elif not head.descriptions or not head.descriptions[0]:
            warnings.append('Missing meta description')
        if head.meta.get('og:url') != url or not head.meta.get('og:image') or not head.meta.get('og:title'):
            warnings.append('Missing or inconsistent social preview')
        expected = 'WebSite' if path == '/' else 'Article'
        try:
            items = [json.loads(raw) for raw in head.structured]
        except ValueError:
            warnings.append('Invalid JSON-LD')
        else:
            if not any(isinstance(item, dict) and item.get('@type') == expected and item.get('url') == url
                       for item in items):
                warnings.append(f'Missing or mismatched {expected} structured data')
    return errors, warnings


def sitemap_checks(xml, published, recent, robots):
    errors = []
    try:
        root = ElementTree.fromstring(xml)
    except ElementTree.ParseError:
        return set(), ['Invalid sitemap XML']
    locations = [node.findtext('{*}loc') or '' for node in root.findall('{*}url')]
    urls = set(locations)
    if not urls or SITE + '/' not in urls:
        errors.append('Sitemap is empty or missing the homepage')
    if len(urls) != len(locations):
        errors.append(f'{len(locations) - len(urls)} duplicate sitemap entries')
    if any(not url.startswith(SITE + '/') or '?' in url or '#' in url for url in urls):
        errors.append('Unexpected origin, query string or fragment in sitemap')
    paths = {url[len(SITE):] for url in urls if url.startswith(SITE + '/')}
    articles = {path for path in paths if path.startswith('/pages/') and path not in ('/pages/', RECENT)}
    for label, missing in [('Published articles absent from sitemap', published - articles),
                           ('Unexpected article URLs in sitemap', articles - published),
                           ('Recent links absent from sitemap', set(recent) - paths),
                           ('Directories absent from sitemap', {'/pages/', RECENT, '/tags/'} - paths)]:
        if missing:
            errors.append(f'{label} ({len(missing)}) — ' + ', '.join(sorted(missing)[:3]))
    rules = RobotFileParser()
    rules.parse(robots.splitlines())
    if SITE + '/sitemap.xml' not in (rules.site_maps() or []):
        errors.append('Missing sitemap declaration in robots.txt')
    blocked = sorted(url for url in urls if not rules.can_fetch('Googlebot', url))
    if blocked:
        errors.append(f'robots.txt blocks {len(blocked)} sitemap URLs including {blocked[0]}')
    return urls, errors


def samples(urls, recent, size, export=None):
    selected = {'/': ['Homepage'], RECENT: ['Directory']}

    def add(path, reason):
        selected.setdefault(path, []).append(reason)

    for path in recent[:3]:
        add(path, 'Recent')
    for url in archive_sample(urls, SITE, size):
        add(url[len(SITE):], 'Archive')
    if export:
        articles = [(url[len(SITE):], stats) for url, stats in export.pages.items()
                    if url.startswith(SITE + '/') and ARTICLE.fullmatch(url[len(SITE):])
                    and url != SITE + RECENT]
        for field in ('clicks', 'impressions'):
            ranked = sorted(articles, key=lambda row: (-getattr(row[1], field), row[0]))
            for path, stats in ranked[:5]:
                if getattr(stats, field):
                    add(path, 'Top ' + field)
    return selected


def render_path(path):
    """Resolve only known local views. No HTTP client, redirects or search backend."""
    from django.test import RequestFactory
    from django.urls import resolve

    request = RequestFactory().get(path, secure=True, HTTP_HOST='vitamindwiki.com')
    match = request.resolver_match = resolve(path)
    if match.url_name not in ('homepage', 'recent_page_list', 'page_detail', 'robots_txt'):
        raise ValueError(f'Unexpected local view for {path}')
    return match.func(request, *match.args, **match.kwargs)


def audit(size=6, export=None):
    from django.http import Http404
    from django.test import override_settings
    from pages.models import Page as Article
    from vdw_server.sitemap_utils import refresh_sitemap

    published = {f'/pages/{slug}/': modified for slug, modified in
                 Article.objects.filter(status='published').order_by().values_list('slug', 'public_modified_date')}
    with TemporaryDirectory() as work, override_settings(SITEMAP_FILE_PATH=Path(work) / 'sitemap.xml'):
        xml = refresh_sitemap(SITE).read_bytes()
    robots = render_path('/robots.txt').content.decode()
    directory = render_path(RECENT)
    recent = Page(directory.content.decode()).articles
    urls, errors = sitemap_checks(xml, set(published), recent, robots)
    if not recent:
        errors.append('No recent article links')
    results = []
    for path, reasons in samples(urls, recent, size, export).items():
        row = {'path': path, 'reasons': reasons, 'errors': [], 'warnings': []}
        results.append(row)
        if path not in published and all(reason.startswith('Top ') for reason in reasons):
            row['warnings'].append('Search URL absent from this local snapshot. Verify separately.')
            row['skipped'] = True
            continue
        try:
            response = directory if path == RECENT else render_path(path)
        except Http404:
            row['errors'].append('Local view returned 404')
            continue
        if response.status_code != 200:
            row['errors'].append(f'Local view returned {response.status_code}')
            continue
        row['errors'], row['warnings'] = inspect_page(path, response.content.decode(), response.headers)
    return {
        'generated': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'latest': max(published.values()).date().isoformat() if published else 'No published articles',
        'urls': len(urls), 'articles': len(published), 'recent': len(recent),
        'search': f'{export.start} – {export.end}' if export else '',
        'errors': errors, 'rows': results,
    }


def summarize(data):
    counts = Counter()
    for row in data['rows']:
        if row.get('skipped'):
            state = 'skipped'
        elif row['errors']:
            state = 'failed'
        else:
            state = 'review' if row['warnings'] else 'passed'
        counts[state] += 1
    return {key: counts[key] for key in ('passed', 'review', 'failed', 'skipped')}


def write_report(data, output):
    template = Engine(dirs=[ROOT / 'scripts']).get_template('seo_report.html')
    counts = summarize(data)
    html = template.render(Context({**data, **counts}, use_l10n=False, use_tz=False))
    output.parent.mkdir(exist_ok=True, parents=True)
    output.write_text(html, encoding='utf-8')
    output.with_suffix('.json').write_text(json.dumps(data, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    return int(bool(data['errors'] or counts['failed']))


def main():
    import django
    from django.conf import settings
    from django.db import DatabaseError

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--search', type=Path, help='Optional Search Console performance ZIP')
    parser.add_argument('--sample-size', type=int, default=6, help='Number of stable archive articles (default 6)')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs/audience/seo-report.html')
    args = parser.parse_args()
    if not 1 <= args.sample_size <= 500 or args.output.suffix.lower() != '.html':
        parser.error('Use a sample size from 1 to 500 and an .html output path')

    os.environ['DJANGO_SETTINGS_MODULE'] = 'vdw_server.settings'
    settings.DATABASES['default']['NAME'] = (ROOT / 'db.sqlite3').as_uri() + '?mode=ro'
    django.setup()
    try:
        export = load_export(args.search) if args.search else None
        data = audit(args.sample_size, export)
        status = write_report(data, args.output)
    except (BadZipFile, OSError, ValueError, DatabaseError, csv.Error) as exc:
        parser.error(str(exc))
    print(f"Local snapshot through {data['latest']} · {data['articles']:,} published articles · "
          f"{data['urls']:,} sitemap URLs")
    print(f"Site errors: {len(data['errors'])} · " +
          ' · '.join(f'{name}: {count}' for name, count in summarize(data).items()))
    print(f'Private report written to {args.output.resolve()} and its JSON companion')
    return status


if __name__ == '__main__':
    raise SystemExit(main())
