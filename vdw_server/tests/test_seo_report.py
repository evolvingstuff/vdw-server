import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings

from pages.models import Page
from pages.recent_cache import clear_recent_pages_cache
from scripts.search_report import Metrics
from scripts.seo_report import (
    RECENT, SITE, audit, inspect_page, render_path, samples, sitemap_checks, summarize, write_report,
)
from scripts.site_check import archive_sample
from site_pages.models import SitePage
from vdw_server.sitemap_utils import _render_xml


PATH = '/pages/article/'
URL = SITE + PATH
HTML = f"""<head><title>Example</title><link rel="Canonical" href="{URL}">
<meta name="description" content="Example summary">
<meta property="og:title" content="Example"><meta property="og:url" content="{URL}">
<meta property="og:image" content="thumbnail">
<script type="application/ld+json">{{"@type":"Article","url":"{URL}"}}</script>
<script src="/static/pages/js/global_search.js?v=1"></script></head>
<body><input id="global-search-input" name="q"><h1>Example</h1><svg><title>Chart</title></svg></body>"""


class SeoReportTests(SimpleTestCase):
    def test_document_head_and_conflicting_robots(self):
        self.assertEqual(inspect_page(PATH, HTML, {}), ([], []))
        bad = HTML.replace('</head>', f'<link rel="canonical" href="{URL}">'
                           '<meta name="Googlebot" content="NoIndex">'
                           '<meta name="robots" content="index"></head>')
        errors, _ = inspect_page(PATH, bad, {})
        self.assertEqual(len(errors), 2)
        self.assertTrue(any('canonical' in error for error in errors))
        errors, _ = inspect_page(PATH, HTML, {'X-Robots-Tag': 'none'})
        self.assertIn('Indexing excluded by robots directive', errors)

    def test_review_items_do_not_fail_the_report(self):
        bad = HTML.replace('Example summary', ' ').replace('<h1>Example</h1>', '').replace('{"@type"', 'bad')
        errors, warnings = inspect_page(PATH, bad, {})
        self.assertEqual(errors, [])
        self.assertEqual(len(warnings), 3)
        self.assertIn('Invalid JSON-LD', warnings)
        self.assertIn('Missing meta description', warnings)
        duplicate = HTML.replace('</head>', '<meta name="description" content="Other"></head>')
        self.assertEqual(inspect_page(PATH, duplicate, {})[1], ['Duplicate meta descriptions'])
        self.assertEqual(inspect_page(RECENT, bad, {})[1], ['Found 0 first-level headings'])

    def test_sitemap_directories_and_robots(self):
        urls = [SITE + path for path in ['/', '/tags/', '/pages/', RECENT, PATH]]
        xml = _render_xml([(url, None) for url in urls])
        robots = f'User-agent: *\nDisallow: /admin/\nSitemap: {SITE}/sitemap.xml'
        self.assertEqual(sitemap_checks(xml, {PATH}, [PATH], robots), (set(urls), []))
        _, errors = sitemap_checks(xml, {PATH}, [PATH], robots.replace('/admin/', '/pages/'))
        self.assertEqual(len(errors), 1)
        self.assertIn('blocks', errors[0])
        _, errors = sitemap_checks(xml.replace(URL, SITE + '/pages/draft/'), {PATH}, [PATH], robots)
        self.assertEqual(len(errors), 3)
        self.assertIn('Invalid sitemap XML', sitemap_checks('<bad', set(), [], robots)[1])

    def test_deterministic_distinct_sample_and_clean_article_paths_only(self):
        urls = [SITE + f'/pages/{n}/' for n in range(50)] + [SITE + RECENT, SITE + '/tags/']
        self.assertEqual(archive_sample(urls, SITE), archive_sample(reversed(urls), SITE))
        export = SimpleNamespace(pages={u: Metrics(4, 100, 5) for u in (
            URL, URL + '?q=private', SITE + '/admin/', SITE + RECENT, 'https://other.test/pages/example/')})
        picks = samples({URL}, [PATH], 6, export)
        self.assertEqual(set(picks), {'/', RECENT, PATH})
        self.assertEqual(picks[PATH], ['Recent', 'Archive', 'Top clicks', 'Top impressions'])
        with self.assertRaisesRegex(ValueError, 'Unexpected local view'):
            render_path('/search/api/')

    def test_json_exit_code_and_escaped_html(self):
        data = {'errors': [], 'rows': [{'path': PATH, 'warnings': ['<script>'], 'errors': [], 'reasons': []}]}
        with TemporaryDirectory() as work:
            output = Path(work) / 'report.html'
            self.assertEqual(write_report(data, output), 0)
            self.assertIn('&lt;script&gt;', output.read_text())
            self.assertEqual(json.loads(output.with_suffix('.json').read_text()), data)
            data['rows'][0]['errors'].append('Missing title')
            self.assertEqual(write_report(data, output), 1)
            self.assertEqual(summarize(data)['review'], 0)
            data.update(rows=[], errors=['Invalid sitemap XML'])
            self.assertEqual(write_report(data, output), 1)


@override_settings(SITE_BASE_URL=SITE)
class LocalSnapshotTests(TestCase):
    def test_uses_real_views_and_preserves_the_configured_sitemap(self):
        self.addCleanup(clear_recent_pages_cache)
        with patch('pages.signals.index_page'), patch('pages.signals.remove_page_from_search'):
            SitePage.objects.create(title='Homepage', page_type='homepage', content_md='Welcome')
            Page.objects.create(title='Article', slug='article', status='published', content_md='Example')
            Page.objects.create(title='Hidden', slug='hidden', status='draft', content_md='Private')
        export = SimpleNamespace(start='2026-01-01', end='2026-01-10',
                                 pages={SITE + '/pages/newer/': Metrics(10, 100, 3)})
        with TemporaryDirectory() as work, patch('requests.sessions.Session.request', side_effect=AssertionError):
            original = Path(work) / 'sitemap.xml'
            original.write_text('untouched')
            with override_settings(SITEMAP_FILE_PATH=original):
                data = audit(export=export)
            self.assertEqual(original.read_text(), 'untouched')
        self.assertEqual(data['errors'], [])
        self.assertEqual(data['articles'], 1)
        self.assertEqual(data['recent'], 1)
        self.assertEqual(summarize(data)['skipped'], 1)
        self.assertEqual(summarize(data)['failed'], 0)
        self.assertEqual({r['path'] for r in data['rows']}, {'/', RECENT, PATH, '/pages/newer/'})
