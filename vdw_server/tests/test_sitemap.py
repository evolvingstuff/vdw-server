from __future__ import annotations

from datetime import datetime, timezone as datetime_timezone
import tempfile
from pathlib import Path
from unittest.mock import patch

from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from pages.models import Page
from site_pages.models import SitePage
from tags.models import Tag
from vdw_server.sitemap_utils import refresh_sitemap
from vdw_server import startup


class SitemapGenerationTests(TestCase):
    def setUp(self):
        self.tempdir = tempfile.TemporaryDirectory()
        self.addCleanup(self.tempdir.cleanup)
        self.sitemap_path = Path(self.tempdir.name) / 'sitemap.xml'

        self.index_patch = patch('pages.signals.index_page')
        self.remove_patch = patch('pages.signals.remove_page_from_search')
        self.index_patch.start()
        self.remove_patch.start()
        self.addCleanup(self.index_patch.stop)
        self.addCleanup(self.remove_patch.stop)

    def test_refresh_sitemap_includes_only_published_entries(self):
        homepage = SitePage.objects.create(
            title='Home',
            page_type='homepage',
            content_md='# Welcome',
            is_published=True,
        )
        SitePage.objects.create(
            title='Hidden',
            slug='hidden',
            page_type='custom',
            content_md='hidden',
            is_published=False,
        )

        published_page = Page.objects.create(
            title='Public Page',
            slug='public-page',
            content_md='content',
            status='published',
        )
        Page.objects.create(
            title='Draft Page',
            slug='draft-page',
            content_md='draft',
            status='draft',
        )

        desired_timestamp = timezone.make_aware(datetime(2024, 1, 2, 3, 4, 5), datetime_timezone.utc)
        internal_timestamp = timezone.make_aware(datetime(2025, 6, 7, 8, 9, 10), datetime_timezone.utc)
        SitePage.objects.filter(pk=homepage.pk).update(
            modified_date=internal_timestamp,
            public_modified_date=desired_timestamp,
        )
        Page.objects.filter(pk=published_page.pk).update(
            modified_date=internal_timestamp,
            public_modified_date=desired_timestamp,
        )

        with override_settings(SITEMAP_FILE_PATH=self.sitemap_path):
            path = refresh_sitemap('https://example.com/')

        self.assertEqual(path, self.sitemap_path)
        xml_payload = self.sitemap_path.read_text()

        self.assertIn('<loc>https://example.com/</loc>', xml_payload)
        self.assertIn('<loc>https://example.com/pages/public-page/</loc>', xml_payload)
        for directory in ('pages/', 'tags/', 'pages/recent/'):
            self.assertEqual(xml_payload.count(f'<loc>https://example.com/{directory}</loc>'), 1)
        self.assertNotIn('draft-page', xml_payload)
        self.assertNotIn('hidden', xml_payload)
        self.assertIn('2024-01-02T03:04:05+00:00', xml_payload)
        self.assertNotIn('2025-06-07T08:09:10+00:00', xml_payload)

    def test_refresh_sitemap_includes_tags_with_published_pages(self):
        used = Tag.objects.create(name='Obesity', slug='obesity')
        draft_only = Tag.objects.create(name='Draft topic', slug='draft-topic')
        Tag.objects.create(name='Unused', slug='unused')
        published = Page.objects.create(title='P', slug='p', content_md='c', status='published')
        draft = Page.objects.create(title='D', slug='d', content_md='c', status='draft')
        editorial = Tag.objects.create(name='Z - Delete page?', slug='z-delete-page')
        published.tags.add(used, editorial)
        draft.tags.add(draft_only)
        timestamp = timezone.make_aware(datetime(2024, 5, 6, 7, 8, 9), datetime_timezone.utc)
        Page.objects.filter(pk=published.pk).update(public_modified_date=timestamp)

        with override_settings(SITEMAP_FILE_PATH=self.sitemap_path):
            refresh_sitemap('https://example.com')
        xml_payload = self.sitemap_path.read_text()

        self.assertIn('<loc>https://example.com/tags/obesity/</loc><lastmod>2024-05-06T07:08:09+00:00</lastmod>',
                      xml_payload)
        self.assertNotIn('/tags/draft-topic/', xml_payload)
        self.assertNotIn('/tags/unused/', xml_payload)
        self.assertNotIn('/tags/z-delete-page/', xml_payload)

    def test_sitemap_view_serves_generated_file(self):
        xml_contents = '<?xml version="1.0" encoding="utf-8"?><urlset></urlset>'
        self.sitemap_path.write_text(xml_contents)

        with override_settings(SITEMAP_FILE_PATH=self.sitemap_path):
            response = self.client.get('/sitemap.xml')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/xml')
        body = b''.join(response.streaming_content).decode('utf-8')
        self.assertEqual(body, xml_contents)

    def test_unchanged_sitemap_avoids_another_download(self):
        with override_settings(SITEMAP_FILE_PATH=self.sitemap_path):
            self.sitemap_path.write_text('<urlset/>')
            first = self.client.get('/sitemap.xml')
            etag = first['ETag']
            first.close()
            self.assertEqual(self.client.get('/sitemap.xml', HTTP_IF_NONE_MATCH=etag).status_code, 304)
            self.sitemap_path.write_text('<urlset><url/></urlset>')
            changed = self.client.get('/sitemap.xml', HTTP_IF_NONE_MATCH=etag)
            self.assertEqual(changed.status_code, 200)
            self.assertNotEqual(changed['ETag'], etag)
            changed.close()

    def test_missing_sitemap_returns_404(self):
        with override_settings(SITEMAP_FILE_PATH=self.sitemap_path):
            response = self.client.get('/sitemap.xml')

        self.assertEqual(response.status_code, 404)


class SitemapStartupTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        startup._sitemap_refresh_attempted = False
        startup._recent_pages_cache_attempted = False

    @override_settings(SITE_BASE_URL='https://example.com')
    @patch('vdw_server.startup.refresh_sitemap')
    def test_refresh_runs_when_configured(self, mock_refresh):
        startup._refresh_sitemap_if_configured()
        mock_refresh.assert_called_once_with('https://example.com')

    @override_settings(SITE_BASE_URL='')
    @patch('vdw_server.startup.refresh_sitemap')
    def test_skip_when_base_url_missing(self, mock_refresh):
        startup._refresh_sitemap_if_configured()
        mock_refresh.assert_not_called()

    @patch('vdw_server.startup.load_recent_pages')
    def test_recent_cache_warmup_runs_once(self, mock_load_recent_pages):
        startup._load_recent_pages_cache()
        startup._load_recent_pages_cache()
        mock_load_recent_pages.assert_called_once_with(force=True)
