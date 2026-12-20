from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path
from unittest.mock import patch

from django.conf import settings
from django.test import SimpleTestCase, TestCase, override_settings

from helper_functions.markdown import (
    add_lazy_loading,
    demote_headings,
    fix_doi_link_periods,
    linkify_bare_doi_urls,
    render_markdown,
)
from helper_functions.seo import generate_meta_description, meta_description_for
from pages.legacy_links import RENAMES, repair_legacy_links
from pages.models import Page
from site_pages.models import SitePage


class MetaDescriptionTests(SimpleTestCase):
    def test_skips_citation_author_and_affiliation_lines(self):
        content = (
            "Inflamm Allergy Drug Targets. 2013 Aug;12(4):239-45.\n\n"
            "Gunville CF1, Mourani PM, Ginde AA.\n\n"
            "1Section of Critical Care, Department of Pediatrics, University of Colorado School of Medicine.\n\n"
            "Vitamin D is well known for its classic role in the maintenance of bone mineral density. "
            "However, vitamin D also has an important influence on the immune system."
        )
        self.assertTrue(generate_meta_description(content).startswith("Vitamin D is well known"))

    def test_strips_markdown_and_section_label_and_truncates(self):
        content = (
            "**Background:** Glutathione is the most abundant endogenous antioxidant and a critical "
            "regulator of oxidative stress, and maintaining optimal levels matters for health. " * 3
        )
        description = generate_meta_description(content)
        self.assertTrue(description.startswith("Glutathione is"))
        self.assertLessEqual(len(description), 155)
        self.assertTrue(description.endswith("…"))

    def test_prefers_findings_over_methods_paragraph(self):
        content = (
            "Methods: A systematic search was performed in PubMed and Scopus up to December 2020 "
            "for studies of vitamin D and COVID-19 severity.\n\n"
            "Results: Low vitamin D was associated with a five-fold higher risk of severe COVID-19 "
            "across the included studies."
        )
        self.assertTrue(generate_meta_description(content).startswith("Low vitamin D was associated"))

    def test_uses_methods_paragraph_when_nothing_else(self):
        content = (
            "Methods: A systematic search was performed in PubMed and Scopus up to December 2020 "
            "for studies of vitamin D and COVID-19 severity."
        )
        self.assertTrue(generate_meta_description(content).startswith("A systematic search"))

    def test_returns_empty_when_no_prose(self):
        content = "#### A heading\n\n* list item\n\n<img src='x.png' alt='image'>"
        self.assertEqual(generate_meta_description(content), "")

    def test_preserves_comparisons_and_ignores_comments_and_list_items(self):
        line = "The study compared groups with levels < 10 and > 20 and recorded the outcomes over three years."
        source = f"<!-- Hidden notes.\n\nHidden {line}\n\n-->\n\n1. Listed {line}\n\n{line}"
        self.assertEqual(generate_meta_description(source), line)

    def test_prefers_findings_to_background(self):
        background = "Background: Researchers have discussed the same question for many years without finding a clear answer."
        finding = "The authors found that the result was similar in both groups after adjusting for baseline differences."
        self.assertEqual(generate_meta_description(background + "\n\nResults: " + finding), finding)

    def test_explicit_meta_description_wins(self):
        page = Page(title="T", content_md="Some long prose paragraph " * 10, meta_description="Explicit.")
        self.assertEqual(meta_description_for(page), "Explicit.")


@override_settings(ALLOWED_HOSTS=['*'])
class SeoHeadTagTests(TestCase):
    def setUp(self):
        for target in ('pages.signals.index_page', 'pages.signals.remove_page_from_search'):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.page = Page.objects.create(
            title="Vitamin D and bones",
            status="published",
            content_md="Vitamin D helps the body absorb calcium, which is needed for strong bones in "
                       "children and adults alike.",
        )

    def test_page_has_canonical_on_primary_domain_without_query(self):
        response = self.client.get(f"/pages/{self.page.slug}/?utm_source=x", HTTP_HOST="www.vitamindwiki.com")
        self.assertContains(
            response, f'<link rel="canonical" href="{settings.SITE_BASE_URL}/pages/{self.page.slug}/">'
        )
        self.assertContains(response, '<meta name="description" content="Vitamin D helps the body absorb')

    def _schema(self, response):
        scripts = re.findall(r'<script type="application/ld\+json">(.*?)</script>', response.content.decode(), re.S)
        self.assertEqual(len(scripts), 1)
        return json.loads(scripts[0])

    def test_article_metadata_uses_safe_json_and_canonical_url(self):
        title = 'Test "</script><script>extra()</script>" & study'
        Page.objects.filter(pk=self.page.pk).update(title=title, meta_description="Curator's description.")
        path = f'/pages/{self.page.slug}/'
        response = self.client.get(path + '?page=2&utm_source=mail')
        schema = self._schema(response)
        self.assertEqual(schema['@type'], 'Article')
        self.assertEqual(schema['headline'], title)
        self.assertEqual(schema['mainEntityOfPage'], settings.SITE_BASE_URL + path)
        self.assertEqual(schema['dateModified'], self.page.public_modified_date.isoformat())
        self.assertEqual(schema['datePublished'], self.page.created_date.isoformat())
        self.assertEqual(schema['description'], "Curator's description.")
        self.assertNotIn('author', schema)
        self.assertNotContains(response, '<script>extra()')
        self.assertContains(response, f'rel="canonical" href="{settings.SITE_BASE_URL}{path}"')

    def test_homepage_placeholder_and_editor_override(self):
        home = SitePage.objects.create(title='Home', page_type='homepage', content_md='Welcome',
                                       meta_description='Welcome to VitaminDWiki')
        schema = self._schema(self.client.get('/?page=3'))
        self.assertEqual(schema['@type'], 'WebSite')
        self.assertEqual(schema['url'], settings.SITE_BASE_URL + '/')
        self.assertIn('browse studies by topic', schema['description'])
        SitePage.objects.filter(pk=home.pk).update(meta_description='Our new introduction.')
        self.assertEqual(self._schema(self.client.get('/'))['description'], 'Our new introduction.')

    def test_share_metadata_and_print_use_public_url_and_escaped_text(self):
        Page.objects.filter(pk=self.page.pk).update(
            title='What is "A" & B?', meta_description='Study groups <5 & >10',
        )
        path = f'/pages/{self.page.slug}/'
        response = self.client.get(path + '?utm_source=personal')
        public = settings.SITE_BASE_URL + path
        self.assertContains(response, '<meta property="og:type" content="article">')
        self.assertContains(response, f'<meta property="og:url" content="{public}">')
        self.assertContains(response, f'data-url="{public}"')
        self.assertContains(response, f'URL: {public}')
        self.assertNotContains(response, 'utm_source=personal')
        self.assertContains(response, '<meta name="twitter:card" content="summary_large_image">')
        for attr, prefix in [('property', 'og'), ('name', 'twitter')]:
            self.assertContains(response, f'{attr}="{prefix}:title" content="What is &quot;A&quot; &amp; B?"')
            self.assertContains(response, f'{attr}="{prefix}:description" content="Study groups &lt;5 &amp; &gt;10"')
            self.assertContains(response, f'{attr}="{prefix}:image" content="{settings.SITE_BASE_URL}/static/pages/images/social-preview.png"')

    def test_social_preview_on_homepage_and_site_pages(self):
        SitePage.objects.create(title='Home', page_type='homepage', content_md='Welcome')
        SitePage.objects.create(title='About', page_type='custom', content_md='Short page')
        for path, title in [('/', settings.HOMEPAGE_TITLE), ('/about/', 'About')]:
            response = self.client.get(path)
            self.assertContains(response, '<meta property="og:type" content="website">')
            self.assertContains(response, f'<meta property="og:title" content="{title}">')
            self.assertNotContains(response, 'data-cite')
        self.assertNotContains(response, 'og:description')

    def test_preview_is_not_advertised(self):
        from django.template.loader import render_to_string
        html = render_to_string('pages/page_detail.html', {
            'page': self.page, 'is_preview': True, 'canonical_url': 'https://example.org/preview/',
        })
        self.assertIn('noindex, nofollow', html)
        self.assertNotIn('application/ld+json', html)
        self.assertNotIn('rel="canonical"', html)
        self.assertNotIn('property="og:', html)
        self.assertNotIn('twitter:card', html)
        self.assertNotIn('article_actions.js', html)
        self.assertNotIn('data-share', html)
        self.assertNotIn('https://example.org/preview/', html)

    def test_shared_scripts_are_cacheable_and_content_cleanup_only_loads_for_articles(self):
        response = self.client.get(f'/pages/{self.page.slug}/')
        for name in ('global_search', 'article_content', 'legacy_box_rendering'):
            self.assertContains(response, f'<script defer src="/static/pages/js/{name}.js?v=')
        self.assertNotContains(self.client.get('/pages/'), 'article_content.js')

    def test_search_terms_are_recovered_from_specific_labels(self):
        markup = 'Holick <a href="/pages/tiki-listpagesphp/">in the title</a>'
        self.assertEqual(repair_legacy_links(markup), 'Holick <a href="/search/?q=Holick">in the title</a>')
        self.assertNotIn('Holick', repair_legacy_links(markup.replace('Holick', 'Other')))

    @override_settings(ENABLE_404_SUGGESTIONS=False, DEBUG=False)
    def test_old_links_and_bookmarks_follow_the_same_mapping(self):
        old, current = next(iter(RENAMES.items()))
        page = Page.objects.create(title='Current', slug=current, status='published', content_md='New page')
        content = f'<a href="/pages/{old}/#part">Keep my wording</a> <a href="/pages/new-pages/">New</a>'
        with self.assertNumQueries(1):
            self.assertEqual(repair_legacy_links(content),
                             f'<a href="/pages/{current}/#part">Keep my wording</a> <a href="/pages/">New</a>')
        for slash in ('', '/'):
            self.assertRedirects(self.client.get(f'/pages/{old}{slash}?utm_source=email'),
                                 f'/pages/{current}/?utm_source=email', status_code=301)
        Page.objects.filter(pk=page.pk).update(status='draft')
        self.assertEqual(repair_legacy_links(f'<a href="/pages/{old}/">Old</a>'), f'<a href="/pages/{old}/">Old</a>')
        self.assertEqual(self.client.get(f'/pages/{old}/').status_code, 404)

    def test_live_page_wins_and_unrelated_links_are_untouched(self):
        Page.objects.create(title='New Pages', slug='new-pages', status='published', content_md='Real content')
        self.assertContains(self.client.get('/pages/new-pages/'), 'Real content')
        html = '<a href="/pages/new-pages/">New</a>'
        self.assertEqual(repair_legacy_links(html), html)
        untouched = '<a href="https://other.test/pages/new-pages/">External</a><a href="/pages/tiki-download-filephp/">PDF</a>'
        with self.assertNumQueries(0):
            self.assertEqual(repair_legacy_links(untouched), untouched)

    def test_slash_and_alias_redirects(self):
        self.assertRedirects(self.client.get('/pages/recent?utm_source=mail'),
                             '/pages/recent/?utm_source=mail', status_code=301)
        path = f'/pages/{self.page.slug}'
        self.assertRedirects(self.client.get(path + '?utm_source=mail'), path + '/?utm_source=mail', status_code=301)
        with patch('pages.views.lookup_path', return_value=self.page.slug):
            self.assertRedirects(self.client.get('/pages/previous-name/'), path + '/', status_code=301)
        self.assertRedirects(self.client.get('/pages/tiki-indexphp/'), '/', status_code=301)

    def _add_pages(self, count):
        for i in range(count):
            Page.objects.create(title=f"Filler page {i}", status="published", content_md="Filler.")

    def test_canonical_keeps_pagination(self):
        self._add_pages(20)
        response = self.client.get("/pages/?page=2")
        self.assertContains(response, f'<link rel="canonical" href="{settings.SITE_BASE_URL}/pages/?page=2">')

    def test_invalid_or_out_of_range_page_numbers_404(self):
        for query in ("?page=2", "?page=99999", "?page=abc", "?page=0"):
            with self.subTest(query=query):
                self.assertEqual(self.client.get(f"/pages/{query}").status_code, 404)
        self.assertEqual(self.client.get("/pages/").status_code, 200)

    def test_article_title_has_no_site_suffix(self):
        response = self.client.get(f"/pages/{self.page.slug}/")
        self.assertContains(response, "<title>Vitamin D and bones</title>")

    def test_stored_html_with_h1_is_demoted_when_displayed(self):
        # Simulate HTML stored before demotion existed.
        Page.objects.filter(pk=self.page.pk).update(
            content_html='<h1 id="intro">Intro</h1><p>x</p><img src="a.png"><img src="b.png">'
        )
        response = self.client.get(f"/pages/{self.page.slug}/")
        self.assertContains(response, '<h2 class="md-h1" id="intro">Intro</h2>')
        self.assertContains(response, '<img src="a.png">')
        self.assertContains(response, '<img loading="lazy" src="b.png">')
        self.assertEqual(response.content.decode().count("<h1"), 1)

    def test_robots_txt(self):
        response = self.client.get("/robots.txt")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response["Content-Type"], "text/plain")
        body = response.content.decode()
        self.assertIn("Disallow: /admin/", body)
        self.assertIn("Disallow: /search/", body)
        self.assertIn(f"Sitemap: {settings.SITE_BASE_URL}/sitemap.xml", body)


class HeadingAndImageTests(SimpleTestCase):
    def test_render_markdown_demotes_headings_keeping_size_class(self):
        html = render_markdown("# Title\n\n## Sub\n\ntext")
        self.assertNotIn("<h1", html)
        self.assertIn('class="md-h1"', html)
        self.assertIn('class="md-h2"', html)

    def test_demote_is_idempotent(self):
        once = demote_headings("<h1>A</h1><h2>B</h2><h6>C</h6>")
        self.assertEqual(once, '<h2 class="md-h1">A</h2><h3 class="md-h2">B</h3><h6 class="md-h6">C</h6>')
        self.assertEqual(demote_headings(once), once)

    def test_html_without_h1_is_untouched(self):
        self.assertEqual(demote_headings("<h2>B</h2>"), "<h2>B</h2>")

    def test_lazy_loading_skips_first_and_existing(self):
        html = add_lazy_loading('<img src="1"><img src="2"><img loading="eager" src="3">')
        self.assertEqual(html, '<img src="1"><img loading="lazy" src="2"><img loading="eager" src="3">')


class DoiLinkTests(SimpleTestCase):
    def test_trailing_period_moves_out_of_doi_link(self):
        html = '<a href="https://doi.org/10.1097/MD.0000000000010702.">doi: 10.1097/MD.0000000000010702.</a> Next.'
        self.assertEqual(
            fix_doi_link_periods(html),
            '<a href="https://doi.org/10.1097/MD.0000000000010702">doi: 10.1097/MD.0000000000010702</a>. Next.',
        )

    def test_render_markdown_fixes_new_content(self):
        html = render_markdown("[doi: 10.1/abc.](https://doi.org/10.1/abc.)")
        self.assertIn('href="https://doi.org/10.1/abc"', html)
        self.assertIn('doi: 10.1/abc</a>.', html)

    def test_idempotent_nested_and_non_doi_links(self):
        nested = '<a href="https://dx.doi.org/10.1/x."><a href="https://doi.org/10.1/x.">doi: 10.1/x.</a>'
        once = fix_doi_link_periods(nested)
        self.assertNotIn('x."', once)
        self.assertEqual(fix_doi_link_periods(once), once)
        other = '<a href="https://example.com/a.">Example.</a>'
        self.assertEqual(fix_doi_link_periods(other), other)


class BareDoiLinkTests(SimpleTestCase):
    def test_bare_doi_url_becomes_link_without_trailing_period(self):
        html = '<p>See https://doi.org/10.1016/j.clnu.2017.08.009. Next sentence.</p>'
        self.assertEqual(
            linkify_bare_doi_urls(html),
            '<p>See <a href="https://doi.org/10.1016/j.clnu.2017.08.009">'
            'https://doi.org/10.1016/j.clnu.2017.08.009</a>. Next sentence.</p>',
        )

    def test_keeps_parentheses_that_belong_to_the_doi(self):
        html = '<p>(https://doi.org/10.1016/S0140-6736(13)61647-5)</p>'
        self.assertIn('href="https://doi.org/10.1016/S0140-6736(13)61647-5"', linkify_bare_doi_urls(html))
        self.assertTrue(linkify_bare_doi_urls(html).endswith('</a>)</p>'))

    def test_skips_existing_links_and_code_and_is_idempotent(self):
        html = ('<a href="https://doi.org/10.1/a">https://doi.org/10.1/a</a> '
                '<code>https://doi.org/10.1/b</code> https://dx.doi.org/10.1/c')
        once = linkify_bare_doi_urls(html)
        self.assertEqual(once.count('<a '), 2)
        self.assertIn('<code>https://doi.org/10.1/b</code>', once)
        self.assertEqual(linkify_bare_doi_urls(once), once)

    def test_render_markdown_links_bare_doi(self):
        self.assertIn('<a href="https://doi.org/10.1/abc">', render_markdown("doi https://doi.org/10.1/abc."))


class HttpsNginxConfigTests(SimpleTestCase):
    def _render(self, provisioning):
        path = Path(settings.BASE_DIR) / "deployment-manager.py"
        spec = importlib.util.spec_from_file_location("deployment_manager_seo", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        deployer = module.DockerDeployment.__new__(module.DockerDeployment)
        deployer.provisioning = provisioning
        return deployer._render_https_nginx()

    def test_alternate_domains_redirect_to_primary(self):
        config = self._render({"primary_domain": "example.com", "alt_domains": ["www.example.com"]})
        self.assertIn("return 301 https://example.com$request_uri;", config)
        self.assertIn("server_name www.example.com;", config)
        self.assertIn("server_name example.com;", config)
        self.assertNotIn("https://$host", config)


class FileIconTests(SimpleTestCase):
    def test_attachment_links_get_sized_icon(self):
        from pages.views import add_file_icons_to_html
        html = add_file_icons_to_html('<a href="https://cdn.example/attachments/pdf/study.pdf">Download the PDF</a>')
        self.assertEqual(
            html,
            '<a href="https://cdn.example/attachments/pdf/study.pdf">'
            '<span class="file-icon" aria-hidden="true">📄</span>Download the PDF</a>',
        )

    def test_other_links_untouched(self):
        from pages.views import add_file_icons_to_html
        for link in ('<a href="https://example.com/page">Page</a>',
                     '<a href="https://cdn.example/attachments/x.unknownext">File</a>'):
            self.assertEqual(add_file_icons_to_html(link), link)


@override_settings(ALLOWED_HOSTS=['*'], TOPIC_INDEX_BACKGROUND_REFRESH=False)
class LlmsTxtTests(TestCase):
    def setUp(self):
        from tags.models import Tag
        from tags.services import reset_topic_index
        import vdw_server.llms_txt as llms
        reset_topic_index()
        llms._cache = None
        self.addCleanup(reset_topic_index)
        for target in ('pages.signals.index_page', 'pages.signals.remove_page_from_search'):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        bone = Tag.objects.create(name='Bone', slug='bone')
        for i in range(5):
            Page.objects.create(title=f'Bone study {i}', status='published', content_md='Text.').tags.add(bone)
        Page.objects.create(title='Overview Bone and Vitamin D', status='published', content_md='Text.')
        Page.objects.create(title='Overview Draft', status='draft', content_md='Text.')

    def test_llms_txt_structure(self):
        response = self.client.get('/llms.txt')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'text/plain; charset=utf-8')
        body = response.content.decode()
        self.assertTrue(body.startswith('# VitaminDWiki\n\n> VitaminDWiki is a comprehensive website'))
        for heading in ('## Start here', '## Overviews', '## Topics', '## Optional'):
            self.assertIn(heading, body)
        self.assertIn(f'- [Overview Bone and Vitamin D]({settings.SITE_BASE_URL}/pages/overview-bone-and-vitamin-d/)', body)
        self.assertNotIn('Overview Draft', body)
        self.assertIn(f'- [Bone]({settings.SITE_BASE_URL}/tags/bone/): 6 pages', body)
