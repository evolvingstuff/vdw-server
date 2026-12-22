from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.test import SimpleTestCase

from scripts.search_report import Metrics, build_context, combine, load_export, report


class SearchReportTests(SimpleTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'export.zip'

    def export(self, rows, *, clicks=4, impressions=130, extra_filter='',
               page='https://vitamindwiki.com/pages/article/', query='vitamin d wiki'):
        with ZipFile(self.path, 'w') as archive:
            archive.writestr('Filters.csv', 'Filter,Value\nSearch type,Web (text-based)\nDate,Custom\n' + extra_filter)
            archive.writestr('Chart.csv', '\ufeffDate,Clicks,Impressions,CTR,Position\n' + ''.join(
                f'2026-01-{day:02},{c},{i},0%,{position}\n' for day, c, i, position in rows))
            for name, dimension, label in [('Pages', 'Top pages', page), ('Queries', 'Top queries', query),
                                            ('Devices', 'Device', 'Mobile')]:
                archive.writestr(name + '.csv', f'{dimension},Clicks,Impressions,CTR,Position\n'
                                 f'"{label}",{clicks},{impressions},0%,5.4\n')
        return load_export(self.path)

    def test_nested_exports_deduplicate_and_normalize_exact_matches(self):
        days = [(1, 10, 200, 1), (2, 8, 100, 2), (3, 4, 100, 5), (4, 6, 300, 10)]
        longer = self.export(days, clicks=16, impressions=430)
        shorter = self.export(days[-1:])
        result = build_context([shorter, longer], days=2)
        self.assertEqual(result['summary'], Metrics(6, 300, 10))
        primary, whole = result['comparisons']
        self.assertEqual(primary['spans'][1]['metrics'], Metrics(10, 400, 8.75))
        self.assertEqual(primary['change'], '-44.4%')
        self.assertEqual(whole['change'], '+50.0%')
        page = result['explorer']['Pages'][0]
        self.assertEqual(page['pace'], 4)
        self.assertEqual(page['prior_impressions'], 100)
        self.assertEqual(page['prior_ctr'], 4)
        self.assertAlmostEqual(page['ctr'], 400/130)
        self.assertIn('Jan 01, 2026 – Jan 03, 2026', report([longer, shorter], days=2))

    def test_adjacent_windows_and_anchor_keep_detail_dates(self):
        older = self.export([(1, 1, 30, 2), (2, 2, 30, 3)], clicks=12)
        recent = self.export([(3, 3, 30, 4), (4, 4, 30, 5)], clicks=5)
        result = build_context([recent, older], days=1, after=date(2026, 1, 3))
        self.assertEqual(result['comparisons'][0]['change'], '+50.0%')
        self.assertEqual(result['explorer']['Pages'][0]['change'], -7)
        self.assertEqual(result['width'], 2)
        self.assertFalse(result['nested'])
        with self.assertRaisesRegex(ValueError, 'Missing daily'):
            build_context([older, recent], days=2, after=date(2026, 1, 4))

    def test_missing_rows_and_inconsistent_residuals_are_unknown(self):
        days = [(1, 0, 0, ''), (2, 1, 30, 1)]
        older = self.export(days, query='other', clicks=1)
        recent = self.export(days[-1:])
        result = build_context([older, recent], days=1)
        self.assertEqual(result['comparisons'][0]['change'], '—')
        for table in result['explorer'].values():
            self.assertIsNone(table[0]['change'])
            self.assertIsNone(table[0]['prior_ctr'])
        self.assertIsNone(result['comparisons'][0]['spans'][0]['metrics'].position)

    def test_invalid_dates_and_filters_are_rejected(self):
        one, two, three = (1, 1, 10, 2), (2, 1, 20, 4), (3, 2, 60, 7)
        for rows in ([one, one], [one, three], [(1, 15, 7, 1)], [(1, 1, 20, 'nan')]):
            with self.assertRaises(ValueError):
                self.export(rows)
        with self.assertRaisesRegex(ValueError, 'filters'):
            self.export([one], extra_filter='Country,United States\n')
        with self.assertRaisesRegex(ValueError, 'property'):
            self.export([one], page='https://vitamindwiki.com.example/pages/article/')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            combine([self.export([one, two]), self.export([(2, 2, 20, 4)])])
        for first, second in [([one], [three]), ([one, two], [two, three]), ([one], [one])]:
            with self.assertRaisesRegex(ValueError, 'adjacent'):
                combine([self.export(first), self.export(second)])

    def test_one_export_escapes_labels_and_separates_zero_click_queries(self):
        query = 'one, two\n</script><img src=x>'
        single = self.export([(i, 0, 20, 4) for i in range(1, 9)], clicks=0, query=query,
                             page='https://vitamindwiki.com/tiki-index.php?page=old')
        data = build_context([single])
        self.assertEqual(len(data['weeks']), 1)
        self.assertEqual(data['weeks'][0]['height'], 0)
        self.assertEqual(data['explorer']['Queries'][0]['name'], query)
        self.assertNotIn('url', data['explorer']['Pages'][0])
        html = report([single])
        self.assertNotIn('<img src=x>', html)
        self.assertIn('&lt;/script&gt;', html)
        self.assertIn(r'\u003C/script\u003E', html)
        self.assertNotIn('Largest click drop', html)

    def test_opportunities_only_include_clicked_article_paths(self):
        export = self.export([(1, 1, 100, 2)], clicks=1, impressions=100)
        export.pages['https://vitamindwiki.com/'] = Metrics(1, 5000, 1)
        export.pages['https://vitamindwiki.com/pages/no-click/'] = Metrics(0, 3000, 5)
        export.pages['https://vitamindwiki.com/pages/far/'] = Metrics(1, 500, 21)
        sections = build_context([export])['sections']
        rows = next(rows for title, _, rows in sections if title == 'Articles worth investigating')
        self.assertEqual([r['name'] for r in rows], ['article'])
