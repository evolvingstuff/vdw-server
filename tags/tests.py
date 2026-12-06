from datetime import datetime, timezone as datetime_timezone
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.utils import timezone

from pages.models import Page
from tags.models import Tag
from tags.services import get_topic_index, reset_topic_index


@override_settings(ALLOWED_HOSTS=['*'], TOPIC_INDEX_BACKGROUND_REFRESH=False)
class TopicBrowserTests(TestCase):
    def setUp(self):
        reset_topic_index()
        self.addCleanup(reset_topic_index)
        for target in ('pages.signals.index_page', 'pages.signals.remove_page_from_search'):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.bone = Tag.objects.create(name='Bone', slug='bone')
        self.infant = Tag.objects.create(name='Infant-Child', slug='infant-child')
        self.rct = Tag.objects.create(name='RCT', slug='rct')
        self.overview_tag = Tag.objects.create(name='Overview', slug='overview')
        self.summary_tag = Tag.objects.create(name='Summary', slug='summary')

        self.old_rct = self._page('Infant bone density – RCT', [self.bone, self.infant], 2020)
        self.new_plain = self._page('Infant bones and vitamin D', [self.bone, self.infant], 2024)
        self.overview = self._page('Overview Bone and vitamin D', [self.bone, self.overview_tag], 2010)
        # Not assigned the tag, but "Bone" is in the title, so it counts (derived tag).
        self.title_only = self._page('Bone fractures in seniors', [], 2022)
        self.draft = self._page('Draft about bone', [self.bone, self.infant], 2025, status='draft')

    def _page(self, title, tags, year, status='published'):
        page = Page.objects.create(title=title, status=status, content_md='Text.')
        page.tags.set(tags)
        Page.objects.filter(pk=page.pk).update(
            public_modified_date=timezone.make_aware(datetime(year, 1, 1), datetime_timezone.utc)
        )
        return page

    def test_counts_include_title_matches_and_skip_drafts(self):
        counts = {t.slug: t.count for t in get_topic_index().topic_counts}
        self.assertEqual(counts['bone'], 4)
        self.assertEqual(counts['infant-child'], 2)

    def test_summary_and_overview_come_only_from_assigned_tags(self):
        page = self._page('Summary and overview of bone studies', [], 2023)
        self.assertEqual({t.slug for t in page.derived_tags.all()}, {'bone'})
        counts = {t.slug: t.count for t in get_topic_index().topic_counts}
        self.assertEqual(counts['overview'], 1)
        self.assertNotIn('summary', counts)

    def test_details_comes_only_from_assigned_tag_and_ranks_after_overview(self):
        details_tag = Tag.objects.create(name='Details', slug='details')
        paywall = self._page('Bone density trial (details behind paywall)', [], 2026)
        self.assertEqual({t.slug for t in paywall.derived_tags.all()}, {'bone'})
        details = self._page('Bone and vitamin D in depth', [self.bone, details_tag], 2015)
        index = get_topic_index()
        pages, _ = index.pages_for(index.tags_for_slugs(['bone']))
        self.assertEqual([p.title for p in pages[:3]], [self.overview.title, details.title, self.old_rct.title])

    def test_update_derived_tags_writes_only_when_changed(self):
        self.assertFalse(self.title_only.update_derived_tags())
        self.title_only.tags.add(self.infant)  # the m2m signal already refreshes derived tags
        self.assertFalse(self.title_only.update_derived_tags())
        Page.objects.filter(pk=self.title_only.pk).update(title='Fractures in seniors')
        self.title_only.refresh_from_db()
        self.assertTrue(self.title_only.update_derived_tags())
        self.assertEqual({t.slug for t in self.title_only.derived_tags.all()}, {'infant-child'})

    def test_combined_counts(self):
        index = get_topic_index()
        total, counts = index.combined_counts(index.tags_for_slugs(['bone', 'infant-child']))
        self.assertEqual(total, 2)
        # 'RCT' is in one title, so that page also counts under RCT.
        self.assertEqual(counts, {'bone': 2, 'infant-child': 2, 'rct': 1})

    def test_search_order_overview_then_rct_then_newest(self):
        index = get_topic_index()
        pages, total = index.pages_for(index.tags_for_slugs(['bone']))
        self.assertEqual(total, 4)
        self.assertEqual(
            [p.title for p in pages],
            [self.overview.title, self.old_rct.title, self.new_plain.title, self.title_only.title],
        )

    def test_single_topic_page_is_indexable_list(self):
        response = self.client.get('/tags/bone/')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '<link rel="canonical"')
        self.assertNotContains(response, 'noindex')
        self.assertContains(response, self.title_only.title)
        self.assertNotContains(response, self.draft.title)

    def test_markdown_link_tools_are_for_staff_only(self):
        quoted = self._page('Bone "quoted" study', [self.bone], 2021)
        url = '/tags/bone/'

        self.assertNotContains(self.client.get(url), 'data-markdown')

        user_model = get_user_model()
        self.client.force_login(user_model.objects.create_user('reader'))
        self.assertNotContains(self.client.get(url), 'data-markdown')

        self.client.force_login(user_model.objects.create_user('editor', is_staff=True))
        response = self.client.get(url)
        self.assertContains(response, 'id="related-links-copy"')
        self.assertContains(
            response,
            f'data-markdown="[Bone &quot;quoted&quot; study](/pages/{quoted.slug}/)"',
        )

    def test_combination_page_is_noindex(self):
        response = self.client.get('/tags/bone/?and=infant-child')
        self.assertContains(response, '<meta name="robots" content="noindex, follow">')
        self.assertNotContains(response, '<link rel="canonical"')
        self.assertContains(response, 'Bone + Infant-Child')
        self.assertContains(response, self.old_rct.title)
        self.assertNotContains(response, self.overview.title)

    def test_old_paginated_links_redirect_to_single_list(self):
        response = self.client.get('/tags/bone/?page=3&and=infant-child')
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], '/tags/bone/?and=infant-child')

    def test_unknown_topic_404s(self):
        self.assertEqual(self.client.get('/tags/nope/').status_code, 404)
        self.assertEqual(self.client.get('/tags/bone/?and=nope').status_code, 404)

    def test_counts_api(self):
        response = self.client.get('/tags/api/counts/?tags=bone,infant-child')
        self.assertEqual(response.json(), {'total': 2, 'counts': {'bone': 2, 'infant-child': 2, 'rct': 1}})
        self.assertEqual(self.client.get('/tags/api/counts/').status_code, 400)

    def test_browser_page_embeds_topics(self):
        response = self.client.get('/tags/')
        self.assertContains(response, '<h1>Topics/Subjects</h1>')
        self.assertContains(response, 'id="topics-data"')
        self.assertContains(response, '"slug": "bone"')

    def test_index_rebuilds_after_a_page_is_saved(self):
        index = get_topic_index()
        page = self._page('Bone news', [self.bone], 2026)
        with patch('tags.services.SIGNATURE_CHECK_SECONDS', 0):
            new_index = get_topic_index()
        self.assertIsNot(new_index, index)
        self.assertIn(page.id, new_index.pages)

    def test_article_footer_shows_tags_with_counts_once_index_is_ready(self):
        url = f'/pages/{self.old_rct.slug}/'
        before = self.client.get(url)  # index not built yet: no waiting, no counts
        self.assertContains(before, 'Click on a tag to see studies:')
        self.assertContains(before, '>Bone</a>')

        get_topic_index()
        after = self.client.get(url)
        self.assertContains(after, '>Bone (4)</a>')
        self.assertContains(after, '>Infant-Child (2)</a>')
        self.assertNotContains(after, 'Tags:</strong>')


class TopicChangeRefreshTests(TestCase):
    """Creating, renaming or deleting a topic updates the affected pages without a reindex."""

    def setUp(self):
        for target in ('pages.signals.index_page', 'pages.signals.remove_page_from_search'):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)
        inline = patch('tags.page_refresh.run_in_background', side_effect=lambda work: work())
        inline.start()
        self.addCleanup(inline.stop)
        client = patch('tags.page_refresh.get_search_client')
        self.search_index = client.start().return_value.index.return_value
        self.addCleanup(client.stop)

        self.overview = Tag.objects.create(name='Overview for doctors', slug='overview-for-doctors')
        self.genes = Page.objects.create(title='229 Genes related to vitamin D', status='published', content_md='x')
        self.genes.tags.set([self.overview])
        self.zinc_page = Page.objects.create(title='Zinc and vitamin D', status='published', content_md='x')
        self.search_index.add_documents.reset_mock()

    def indexed(self):
        return {doc['id']: doc for call in self.search_index.add_documents.call_args_list for doc in call.args[0]}

    def test_new_topic_links_and_reindexes_pages_with_it_in_the_title(self):
        with self.captureOnCommitCallbacks(execute=True):
            zinc = Tag.objects.create(name='Zinc', slug='zinc')
        self.assertIn(zinc, self.zinc_page.derived_tags.all())
        self.assertIn('Zinc', self.indexed()[self.zinc_page.pk]['tags'])
        self.assertNotIn(self.genes.pk, self.indexed())

    def test_rename_reindexes_tagged_pages_with_the_new_rank(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.overview.name = 'For doctors'
            self.overview.save()
        doc = self.indexed()[self.genes.pk]
        self.assertEqual(doc['tags'], ['For doctors'])
        self.assertEqual(doc['search_priority'], 0)

    def test_saving_without_changes_does_nothing(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.overview.save()
        self.search_index.add_documents.assert_not_called()

    def test_delete_reindexes_pages_that_had_it(self):
        with self.captureOnCommitCallbacks(execute=True):
            self.overview.delete()
        self.assertEqual(self.indexed()[self.genes.pk]['tags'], [])
