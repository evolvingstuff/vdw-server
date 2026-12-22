from collections import Counter
import re
import sqlite3
from unittest.mock import patch

from django.test import SimpleTestCase

from pages.article_images import CDN
from pages.legacy_links import repair_imported_references, repair_topic_links
from pages.views import prepare_content_html
from scripts.link_audit import report, scan


class ArchiveReferencesTests(SimpleTestCase):
    def test_resolver_keeps_label_and_sentence_punctuation(self):
        broken = '<a href="https://doi.org/https">doi: https</a>://doi.org/10.1136/bmj.h134.'
        repaired = '<a href="https://doi.org/10.1136/bmj.h134">doi: https://doi.org/10.1136/bmj.h134</a>.'
        self.assertEqual(prepare_content_html(broken), repaired)
        self.assertEqual(prepare_content_html(repaired), repaired)
        self.assertEqual(re.sub('<[^>]+>', '', broken), re.sub('<[^>]+>', '', repaired))
        for other in ('10.1101/2020.01.31.929Q42', '10.1136/bmj.h134/other', '10.1136/bmj.h134?x=1'):
            unknown = broken.replace('10.1136/bmj.h134', other)
            self.assertEqual(repair_imported_references(unknown), unknown)

    def test_remove_quotes_only_for_checked_dois(self):
        doi = 'https://doi.org/10.1016/j.nutres.2019.08.003'
        self.assertEqual(repair_imported_references(f'<a href="&quot;{doi}&quot;">Paper</a>'),
                         f'<a href="{doi}">Paper</a>')
        unrelated = '<a href="&quot;https://other.example/path&quot;">Another</a>'
        self.assertEqual(repair_imported_references(unrelated), unrelated)

    def test_verified_attachment_paths_only(self):
        bad = f'<a href="{CDN}mpeg/matthews-interview.mp3#t=5">Audio</a>'
        self.assertEqual(repair_imported_references(bad), bad.replace('mpeg/', 'mp3/'))
        bmp = f'<img src="{CDN}x-ms-bmp/mushroom.bmp">'
        self.assertEqual(repair_imported_references(bmp), bmp.replace('x-ms-bmp/', 'bmp/'))
        for other in (bad.replace('matthews', 'something'), bad.replace(CDN, 'https://example.com/')):
            self.assertEqual(repair_imported_references(other), other)

    def test_standalone_document_keeps_exact_target(self):
        name = 'life-purpose.pdf'
        url = CDN + 'pdf/' + name
        img = f'<img src="{url}" alt="image" width="1000">'
        self.assertEqual(repair_imported_references(f'<p>{img}</p>'), f'<p><a href="{url}">{name}</a></p>')
        self.assertIn('file-icon', prepare_content_html(f'<p>{img}</p>'))
        for other in (f'<p><a href="/">{img}</a></p>', '<p>' + img.replace(name, 'unknown.pdf') + '</p>'):
            self.assertEqual(repair_imported_references(other), other)

    def test_exact_category_only_when_populated_and_unambiguous(self):
        old = 'all-items-in-category-uv-and-vitamin-d'
        before = f'<a href="/tags/{old}/">All items in category UV and Vitamin D</a>'
        with patch('pages.views.topic_counts_if_ready', return_value={'uv': 5}):
            self.assertEqual(prepare_content_html(before), before.replace(old, 'uv'))
        for known in (None, {'uv': 0}, {'uv-and-vitamin-d': 2, 'uv': 3}, {old: 2, 'uv': 3}, {'uva': 5}):
            self.assertEqual(repair_topic_links(before, known), before)
        condition = before.replace('/">', '/?and=other">')
        self.assertEqual(repair_topic_links(condition, {'uv': 5}), condition)


class LinkAuditTests(SimpleTestCase):
    def test_audit_uses_published_rows_counts_and_escapes_markup(self):
        db = sqlite3.connect(':memory:')
        self.addCleanup(db.close)
        db.executescript("""
            CREATE TABLE posts_post(id, slug, aliases, status, content_html);
            CREATE TABLE tags_tag(id, slug);
            CREATE TABLE posts_post_derived_tags(page_id, tag_id);
            INSERT INTO tags_tag VALUES(1,'uv');
            INSERT INTO posts_post_derived_tags VALUES(1,1);
            INSERT INTO posts_post VALUES(2,'draft','','draft','<a href="/pages/other/">x</a>');
        """)
        body = ('<a href="/tags/all-items-in-uv/">UV</a><a href="/pages/alias/">Alias</a>'
                '<a href="/pages/draft/">Draft</a><a href="#exists">x</a><a id="exists"></a>'
                '<a href="#&lt;script&gt;">Missing</a><!--<a href="/pages/hidden/">x</a>-->'
                f'<img src="{CDN}bad.png"><img src="{CDN}bad.png">')
        db.execute("INSERT INTO posts_post VALUES(1,'first','/pages/alias/','published',?)", (body,))
        totals, issues = scan(db, inventory=set(), checks={CDN+'bad.png': [404]})
        self.assertEqual(totals['topic'], 1)
        self.assertEqual(totals['articles'], 1)
        self.assertEqual(list(issues['Article missing from snapshot']), ['/pages/draft/'])
        self.assertEqual(issues['CDN returned 404'][CDN+'bad.png'], Counter(first=2))
        output = report(totals, issues, 'test')
        self.assertIn('#&lt;script&gt;', output)
        self.assertNotIn('<script>', output)
