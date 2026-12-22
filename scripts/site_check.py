"""Public release checks and a small, repeatable sample of indexable pages."""
import argparse
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
import re
import time
from xml.etree import ElementTree

import requests

ROOT = Path(__file__).resolve().parents[1]
SITE = 'https://vitamindwiki.com'
SEARCH_JS = '/static/pages/js/global_search.js'


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.canonicals, self.scripts, self.articles = [], [], []
        self.titles, self.headings, self.meta = [], 0, {}
        self.search = False
        self.in_title = False
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == 'link' and a.get('rel') == 'canonical':
            self.canonicals.append(a.get('href'))
        if tag == 'meta':
            self.meta[a.get('name')] = a.get('content', '') or ''
        if tag == 'title':
            self.in_title = True
            self.titles.append('')
        if tag == 'h1':
            self.headings += 1
        if tag == 'input' and a.get('id') == 'global-search-input' and a.get('name') == 'q':
            self.search = True
        if tag == 'script' and a.get('src'):
            self.scripts.append(a['src'])
        if (tag == 'a' and 'recent-link' in (a.get('class') or '').split()
                and re.fullmatch('/pages/[a-zA-Z0-9_-]+/', a.get('href') or '')):
            self.articles.append(a['href'])

    def handle_data(self, data):
        if self.in_title:
            self.titles[-1] += data

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False


def archive_sample(urls, base, size=6):
    """Use the same stable set of archive articles in the manual and offline checks."""
    articles = (url for url in urls if url.startswith(base + '/pages/')
                and url != base + '/pages/recent/'
                and re.fullmatch('/pages/[a-z0-9_-]+/', url[len(base):]))
    return sorted(articles, key=lambda url: sha256(url.encode()).digest())[:size]


def check(base=SITE, *, seo=False, compare_asset=False, get=requests.get):
    failures, warnings = [], []

    def fetch(path):
        response = get(base + path, timeout=15, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f'{path} returned HTTP {response.status_code}')
        return response

    def inspect(path):
        response = fetch(path)
        page = Page(response.text)
        if not page.search:
            failures.append(path + ' search form missing')
        if len(page.titles) != 1 or not page.titles[0].strip():
            failures.append(path + ' missing or duplicate title')
        if seo:
            if page.canonicals != [base + path]:
                failures.append(path + ' canonical mismatch')
            robots = page.meta.get('robots', '') + ',' + response.headers.get('X-Robots-Tag', '')
            if re.search(r'\b(noindex|none)\b', robots, re.I):
                failures.append(path + ' excluded from indexing')
            if not page.meta.get('description', '').strip():
                warnings.append(path + ' missing description')
            if page.headings != 1:
                warnings.append(f'{path} has {page.headings} first-level headings')
        return page

    home = inspect('/')
    script = next((url for url in home.scripts if url.partition('?')[0] == SEARCH_JS), '')
    if not script:
        failures.append('Missing site search script')
    else:
        js = fetch(script).content
        if b'global-search-input' not in js:
            failures.append('Invalid search script')
        if compare_asset and js != (ROOT/'pages/static/pages/js/global_search.js').read_bytes():
            failures.append('Live search script differs from this release')
    hits = fetch('/search/api/?q=vitamin&limit=3').json().get('hits')
    if not hits:
        failures.append('Search returned no article for vitamin')
    recent = Page(fetch('/pages/recent/').text).articles
    if not recent:
        failures.append('No recent article links')
    else:
        inspect(recent[0])
    if seo:
        robots = fetch('/robots.txt').text
        if base + '/sitemap.xml' not in robots or re.search(r'(?im)^Disallow:\s*/[ \t]*$', robots):
            failures.append('Check robots.txt and its sitemap declaration')
        root = ElementTree.fromstring(fetch('/sitemap.xml').content)
        locations = [node.text or '' for node in root.findall('{*}url/{*}loc')]
        urls = set(locations)
        if not urls or len(urls) != len(locations) or base + '/' not in urls:
            failures.append('Sitemap empty, duplicated or missing home')
        if any(not url.startswith(base + '/') or '#' in url or '?' in url for url in urls):
            failures.append('Unexpected sitemap URL')
        missing = {base + path for path in recent} - urls
        if missing:
            failures.append(f'{len(missing)} recent URLs absent from sitemap')
        sample = archive_sample(urls, base)
        for url in sample:
            inspect(url[len(base):])
        print(f'{len(urls):,} sitemap URLs, {len(recent)} recent links, {len(sample)} archive samples')
    return failures, warnings


def verify_release(base, attempts=3):
    for attempt in range(attempts):
        try:
            errors, _ = check(base, compare_asset=True)
        except (ValueError, requests.RequestException) as exc:
            errors = [str(exc)]
        if not errors:
            print('Public homepage, release script, search, recent list and article passed.')
            return True
        print('Release check failed:', *errors)
        if attempt + 1 < attempts:
            time.sleep(5)
    return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--release', action='store_true')
    args = parser.parse_args()
    if args.release:
        raise SystemExit(0 if verify_release(SITE) else 1)
    errors, warnings = check(seo=True)
    for note in warnings:
        print('Review:', note)
    for error in errors:
        print('Failed:', error)
    raise SystemExit(int(bool(errors)))
