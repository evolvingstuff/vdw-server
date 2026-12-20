from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from django.test import SimpleTestCase

from scripts.traffic_report import Daily, Export, check_traffic, compare, load_export, merge, report


class TrafficReportTests(SimpleTestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'export.zip'

    def export(self, rows, source='Direct / None', google=False):
        with ZipFile(self.path, 'w') as archive:
            archive.writestr('visitors.csv', 'date,visits,pageviews,bounce_rate\n' + rows)
            archive.writestr('sources.csv', 'name,visitors,bounce_rate,visit_duration\n'
                             f'{source},150,100,1\n')
            archive.writestr('conversions.csv', 'name,unique_conversions,total_conversions\n'
                             'Research link clicked,3,5\n')
            archive.writestr('entry_pages.csv', 'name,total_entrances\n/pages/first/,8\n/search/?q=private,1\n')
            archive.writestr('channels.csv', 'name,visitors\nOrganic Video,4\n')
        return load_export(self.path, google)

    def test_overlaps_count_once_and_aggregate_goals_only_match_exact_dates(self):
        both = self.export('2026-01-01,20,21,80\n2026-01-02,25,50,60\n')
        recent = self.export('2026-01-02,25,50,60\n')
        html = report([both, recent], days=1)
        self.assertIn('<td>Visits</td><td>20</td><td>25</td><td>+25.0%</td>', html)
        self.assertIn('Research link clicked</td><td>—</td><td>3 / 5 / 20.00</td>', html)
        self.assertIn('Citation copied</td><td>—</td><td>—</td>', html)
        self.assertIn('Organic Video</td><td>—</td><td>4</td><td>—</td>', html)
        conflict = self.export('2026-01-02,30,50,60\n')
        with self.assertRaisesRegex(ValueError, 'Conflicting'):
            merge([both, conflict])

    def test_filter_mistakes_and_partial_periods(self):
        with self.assertRaisesRegex(ValueError, 'Google-only'):
            self.export('2026-01-01,1,1,100\n', source='Google')
        with self.assertRaisesRegex(ValueError, 'filtered'):
            self.export('2026-01-01,1,1,100\n', google=True)
        with self.assertRaisesRegex(ValueError, 'hourly'):
            self.export('2026-01-01 11:00:00,1,1,100\n')
        with self.assertRaisesRegex(ValueError, 'consecutive'):
            self.export('2026-01-01,1,1,100\n2026-01-03,1,1,100\n')
        with self.assertRaisesRegex(ValueError, 'missing'):
            report([self.export('2026-01-01,1,1,100\n')], days=1)

    def test_spikes_are_flagged_without_subtraction_and_labels_are_escaped(self):
        site = self.export('2026-01-01,20,30,75\n2026-01-02,1000,1010,99\n'
                           '2026-01-03,10,15,50\n2026-01-04,40,80,30\n', source='<script>alert(1)</script>')
        self.assertEqual(len(check_traffic([site])['spikes']), 1)
        html = report([site], days=2)
        self.assertIn('1,020', html)
        self.assertNotIn('<script>', html)
        self.assertIn('&lt;script&gt;', html)

    def test_selected_dates_and_google_entries(self):
        rows = '2026-01-01,0,0,0\n2026-01-02,10,20,80\n2026-01-03,30,50,40\n'
        html = report([self.export(rows)], [self.export(rows, source='Google', google=True)],
                      days=1, after=date(2026, 1, 2))
        self.assertIn('Visits</td><td>0</td><td>10</td><td>—</td>', html)
        self.assertIn('/pages/first/', html)
        self.assertNotIn('q=private', html)

    def test_rates_use_total_visits_and_weighted_bounces(self):
        days = {date(2026, 1, i): Daily(n, views, bounce)
                for i, n, views, bounce in [(1, 90, 90, 100), (2, 10, 20, 0), (3, 5, 10, 0), (4, 5, 10, 0)]}
        result = compare([Export(days, [], {}, [])],
                         [(date(2026, 1, 1), date(2026, 1, 2)), (date(2026, 1, 3), date(2026, 1, 4))], 'All')
        self.assertIn(('Pages per visit', '1.10', '2.00', '+81.8%'), result['metrics'])
        self.assertIn(('Estimated non-bounce visits', '10', '10', '+0.0%'), result['metrics'])
