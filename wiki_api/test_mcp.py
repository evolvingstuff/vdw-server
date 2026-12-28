import base64
import json
from datetime import datetime, timezone as datetime_timezone
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from pages.models import Page
from tags.models import Tag
from tags.services import TopicPage, reset_topic_index
from wiki_api.mcp import FETCH_CHARS, MODERN_VERSION, TOOLS, instructions

MODERN_META = {
    'io.modelcontextprotocol/protocolVersion': MODERN_VERSION,
    'io.modelcontextprotocol/clientCapabilities': {},
    'io.modelcontextprotocol/clientInfo': {'name': 'test-client', 'version': '1.0'},
}


@override_settings(
    ALLOWED_HOSTS=['*'],
    TOPIC_INDEX_BACKGROUND_REFRESH=False,
    SITE_BASE_URL='https://wiki.example.com',
    MCP_ALLOWED_ORIGINS=['http://localhost:6274'],
)
class McpTests(TestCase):
    def setUp(self):
        reset_topic_index()
        self.addCleanup(reset_topic_index)
        for target in ('pages.signals.index_page', 'pages.signals.remove_page_from_search'):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)

        self.bone = Tag.objects.create(name='Bone', slug='bone')
        self.infant = Tag.objects.create(name='Infant-Child', slug='infant-child')
        self.overview_tag = Tag.objects.create(name='Overview', slug='overview')
        self.overview = self._page('Overview Bone and vitamin D', [self.bone, self.overview_tag], 2010,
                                   content_md='See [study](/pages/infant-bones/).')
        self.infant_page = self._page('Infant bones and vitamin D', [self.bone, self.infant], 2024)
        self.long_page = self._page('Long bone review', [self.bone], 2022, content_md='x' * (FETCH_CHARS + 500))

    def _page(self, title, tags, year, content_md='Text.'):
        page = Page.objects.create(title=title, status='published', content_md=content_md)
        page.tags.set(tags)
        Page.objects.filter(pk=page.pk).update(
            public_modified_date=timezone.make_aware(datetime(year, 1, 1), datetime_timezone.utc)
        )
        return page

    def _post(self, message, path='/mcp', **headers):
        body = message if isinstance(message, (str, bytes)) else json.dumps(message)
        return self.client.post(path, data=body, content_type='application/json', **headers)

    # --- legacy (initialize-based) clients ------------------------------------------------

    def _legacy(self, method, params=None, request_id=1, **headers):
        message = {'jsonrpc': '2.0', 'id': request_id, 'method': method}
        if params is not None:
            message['params'] = params
        return self._post(message, **headers)

    def _legacy_call(self, name, arguments):
        response = self._legacy('tools/call', {'name': name, 'arguments': arguments},
                                HTTP_MCP_PROTOCOL_VERSION='2025-06-18')
        self.assertEqual(response.status_code, 200)
        return response.json()['result']

    def test_initialize_agrees_on_a_supported_version(self):
        response = self._legacy('initialize', {
            'protocolVersion': '2025-06-18', 'capabilities': {}, 'clientInfo': {'name': 'c', 'version': '1'},
        })
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['id'], 1)
        result = data['result']
        self.assertEqual(result['protocolVersion'], '2025-06-18')
        self.assertEqual(result['capabilities'], {'tools': {}})
        self.assertEqual(result['serverInfo']['name'], 'vitamindwiki')
        self.assertEqual(result['serverInfo']['websiteUrl'], 'https://wiki.example.com')
        self.assertIn('VitaminDWiki', result['instructions'])
        self.assertNotIn('Mcp-Session-Id', response)

    def test_initialize_with_an_unknown_version_offers_the_newest_legacy_one(self):
        result = self._legacy('initialize', {'protocolVersion': '2024-01-01'}).json()['result']
        self.assertEqual(result['protocolVersion'], '2025-11-25')

    def test_notifications_are_accepted_without_a_body(self):
        response = self._post({'jsonrpc': '2.0', 'method': 'notifications/initialized'})
        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.content, b'')

    def test_ping(self):
        self.assertEqual(self._legacy('ping').json()['result'], {})

    def test_tools_list_all_read_only(self):
        tools = self._legacy('tools/list').json()['result']['tools']
        self.assertEqual(
            [t['name'] for t in tools],
            ['search', 'fetch', 'continue_page', 'find_topics', 'topic_pages', 'recent_pages',
             'preview_pages', 'list_pdfs', 'read_pdf'],
        )
        for tool in tools:
            self.assertTrue(tool['annotations']['readOnlyHint'], tool['name'])
            self.assertEqual(tool['inputSchema']['type'], 'object', tool['name'])
            self.assertFalse(tool['inputSchema']['additionalProperties'], tool['name'])

    @patch('wiki_api.pdfs._pages', return_value=['First page', 'Second page'])
    def test_pdf_tools_across_protocols_and_article_permissions(self, pages):
        url = 'https://d378j1rmrlek7x.cloudfront.net/attachments/pdf/paper.pdf'
        study = self._page('PDF study', [self.bone], 2023, content_md='x' * FETCH_CHARS + f'\n\n[paper]({url})')
        ref = {'id': f'page:{study.pk}'}
        listed = self._legacy_call('list_pdfs', ref)['structuredContent']
        self.assertEqual(listed['total'], 1)
        self.assertEqual(listed['results'][0]['url'], url)
        args = {'id': listed['id'], 'pdf_id': listed['results'][0]['pdf_id'], 'page': 2}
        result = self._modern('tools/call', {'name': 'read_pdf', 'arguments': args}).json()['result']
        data = result['structuredContent']
        self.assertEqual(data, json.loads(result['content'][0]['text']))
        self.assertEqual(data['pages'], [{'page': 2, 'text': 'Second page'}])
        self.assertEqual(data['article_url'], f'https://wiki.example.com/pages/{study.slug}/')
        self.assertEqual(data['url'], url)
        self.assertNotIn('next_page', data)
        for invalid in ({'id': self.long_page.slug}, {'pdf_id': url}, {'page': 0},
                        {'offset': -1}, {'page': True}, {'url': url}):
            self.assertTrue(self._legacy_call('read_pdf', {**args, **invalid})['isError'])
        tag = Tag.objects.create(name='Z - Delete page?')
        study.tags.add(tag)
        self.assertTrue(self._legacy_call('list_pdfs', ref)['isError'])
        self.assertTrue(self._legacy_call('read_pdf', args)['isError'])
        study.tags.remove(tag)
        Page.objects.filter(pk=study.pk).update(status='draft')
        self.assertTrue(self._legacy_call('list_pdfs', ref)['isError'])
        self.assertTrue(self._legacy_call('read_pdf', args)['isError'])
        Page.objects.filter(pk=study.pk).update(status='published', content_html='<p>Removed</p>')
        self.assertTrue(self._legacy_call('read_pdf', args)['isError'])
        pages.assert_called_once()

    def test_search_returns_ids_titles_urls(self):
        hits = {'hits': [{'id': 1, 'title': 'Overview Bone', 'slug': 'overview-bone',
                          'search_priority': 8, 'modified_date': 1704067200}], 'totalHits': 1}
        with patch('wiki_api.queries.search_pages', return_value=hits) as search_pages:
            result = self._legacy_call('search', {'query': 'bone'})
        search_pages.assert_called_once_with('bone', limit=25, offset=0, excluded_tag=None)
        self.assertNotIn('next_offset', result['structuredContent'])
        self.assertFalse(result['isError'])
        self.assertEqual(result['structuredContent']['results'], [{
            'id': 'overview-bone', 'title': 'Overview Bone', 'url': 'https://wiki.example.com/pages/overview-bone/',
            'type': 'overview', 'updated': '2024-01-01',
        }])
        self.assertEqual(json.loads(result['content'][0]['text']), result['structuredContent'])

    def test_search_says_how_to_see_more(self):
        hits = {'hits': [{'id': 1, 'title': 'Overview Bone', 'slug': 'overview-bone',
                          'search_priority': 8, 'modified_date': 1704067200}], 'totalHits': 300}
        with patch('wiki_api.queries.search_pages', return_value=hits) as search_pages:
            result = self._legacy_call('search', {'query': 'bone', 'limit': 1, 'offset': 40})
        search_pages.assert_called_once_with('bone', limit=1, offset=40, excluded_tag=None)
        self.assertEqual(result['structuredContent']['next_offset'], 41)
        self.assertEqual(result['structuredContent']['total'], 300)

    def test_search_down_says_to_use_topics(self):
        from meilisearch.errors import MeilisearchCommunicationError
        with patch('wiki_api.queries.search_pages', side_effect=MeilisearchCommunicationError('down')), \
                self.assertLogs('wiki_api.queries', level='ERROR'):
            result = self._legacy_call('search', {'query': 'bone'})
        self.assertTrue(result['isError'])
        self.assertIn('Search is temporarily unavailable', result['content'][0]['text'])

    def test_fetch_reads_a_page(self):
        result = self._legacy_call('fetch', {'id': self.overview.slug})
        page = result['structuredContent']
        self.assertEqual(page['id'], self.overview.slug)
        self.assertEqual(page['url'], f'https://wiki.example.com/pages/{self.overview.slug}/')
        self.assertIn('(https://wiki.example.com/pages/infant-bones/)', page['text'])
        self.assertEqual(page['metadata']['type'], 'overview')
        self.assertEqual(page['metadata']['topics'], ['bone', 'overview'])
        self.assertIsNone(page['metadata']['next_start'])

    def test_long_page_continues(self):
        first = self._legacy_call('fetch', {'id': self.long_page.slug})['structuredContent']
        self.assertEqual(len(first['text']), FETCH_CHARS)
        self.assertEqual(first['metadata']['next_start'], FETCH_CHARS)
        rest = self._legacy_call('continue_page', {'id': self.long_page.slug, 'start': FETCH_CHARS})
        self.assertEqual(len(rest['structuredContent']['text']), 500)
        self.assertIsNone(rest['structuredContent']['metadata']['next_start'])

    def test_topics_and_topic_pages_and_recent(self):
        found = self._legacy_call('find_topics', {'query': 'bon'})['structuredContent']
        self.assertEqual(found['results'][0]['slug'], 'bone')
        listed = self._legacy_call('topic_pages', {'topics': ['bone', 'infant-child']})['structuredContent']
        self.assertEqual([r['title'] for r in listed['results']], ['Infant bones and vitamin D'])
        newest = self._legacy_call('recent_pages', {'limit': 1})['structuredContent']
        self.assertEqual([r['title'] for r in newest['results']], ['Infant bones and vitamin D'])

    def test_larger_limit_only_for_mcp_topics(self):
        tools = self._legacy('tools/list').json()['result']['tools']
        limits = {t['name']: t['inputSchema']['properties'].get('limit') for t in tools}
        self.assertEqual(limits['topic_pages']['maximum'], 1000)
        self.assertEqual(limits['topic_pages']['default'], 50)
        self.assertEqual(limits['recent_pages']['maximum'], 200)
        for name, arguments in [('topic_pages', {'topics': ['bone'], 'limit': 1001}),
                                ('recent_pages', {'limit': 201})]:
            self.assertTrue(self._legacy_call(name, arguments)['isError'])
        self.assertEqual(self.client.get('/api/topic-pages/?topics=bone&limit=201').status_code, 400)
        normal = self._legacy_call('topic_pages', {'topics': ['bone'], 'limit': 200})
        self.assertIn('url', normal['structuredContent']['results'][0])
        self.assertEqual(json.loads(normal['content'][0]['text']), normal['structuredContent'])

    def test_topic_directory_paginates_and_allows_large_requests(self):
        all_topics = self._legacy_call('find_topics', {'limit': 1000})
        directory = json.loads(all_topics['content'][0]['text'])
        self.assertEqual(directory['total'], 3)
        first = self._legacy_call('find_topics', {'limit': 1})['structuredContent']
        rest = self._legacy_call('find_topics', {'offset': first['next_offset']})['structuredContent']
        self.assertEqual(first['results'] + rest['results'], directory['results'])
        self.assertNotIn('next_offset', rest)
        self.assertEqual(self.client.get('/api/topics/?offset=1').json(), rest)
        self.assertEqual(self.client.get('/api/topics/?limit=101').status_code, 400)
        for args in ({'offset': -1}, {'limit': 1001}):
            self.assertTrue(self._legacy_call('find_topics', args)['isError'])

    def test_review_tag_excludes_pages_from_every_ai_listing_and_read(self):
        from tags.services import get_topic_index

        review = Tag.objects.create(name='Z - Delete page?')
        self.infant_page.tags.add(review)
        reset_topic_index()
        # An article can be in several topics. Keep the public index and stored content intact.
        self.assertEqual(get_topic_index().count_by_slug['bone'], 3)
        topics = self._legacy_call('find_topics', {})['structuredContent']
        self.assertEqual({r['slug']: r['pages'] for r in topics['results']}, {'bone': 2, 'overview': 1})
        for limit in (1, 1000):
            result = self._legacy_call('topic_pages', {'topics': ['bone'], 'limit': limit})
            data = json.loads(result['content'][0]['text'])
            self.assertEqual(data['total'], 2)
            self.assertNotIn(self.infant_page.title, str(data))
        result = self._legacy_call('recent_pages', {'limit': 1})['structuredContent']
        self.assertEqual(result['results'][0]['title'], self.long_page.title)
        self.assertEqual((result['total'], result['next_offset']), (2, 1))
        self.assertTrue(self._legacy_call('topic_pages', {'topics': [review.slug]})['isError'])
        for ref in (self.infant_page.slug, f'page:{self.infant_page.pk}'):
            self.assertTrue(self._legacy_call('fetch', {'id': ref})['isError'])
            self.assertTrue(self._legacy_call('continue_page', {'id': ref, 'start': 0})['isError'])
        self.assertEqual(self.client.get(f'/api/pages/{self.infant_page.slug}/').status_code, 404)
        self.assertEqual(self.client.get('/api/topic-pages/?topics=bone,infant-child').json()['total'], 0)
        self.assertEqual(get_topic_index().count_by_slug['bone'], 3)
        self.infant_page.tags.remove(review)
        self.assertFalse(self._legacy_call('fetch', {'id': self.infant_page.slug})['isError'])

    @patch('search.search.get_search_client')
    def test_search_excludes_stale_index_and_overview_candidates_before_paging(self, client):
        review = Tag.objects.create(name='Z - Delete page?')
        self.infant_page.tags.add(review)
        self.overview.tags.add(review)
        index = client.return_value.index.return_value
        # A stale main hit, plus an excluded overview injected by the database fallback.
        hits = [{'id': p.pk, 'title': p.title, 'slug': p.slug, 'tags': ['Bone'], 'modified_date': 1}
                for p in (self.infant_page, self.long_page)]
        index.search.side_effect = [{'hits': hits, 'estimatedTotalHits': 2}, {'hits': hits}]
        page = self._legacy_call('search', {'query': 'bone', 'limit': 1})['structuredContent']
        self.assertEqual([row['id'] for row in page['results']], [self.long_page.slug])
        self.assertEqual(page['total'], 1)
        self.assertNotIn('next_offset', page)
        for call in index.search.call_args_list:
            self.assertEqual(call.args[1]['filter'], 'status = published AND tags != "Z - Delete page?"')

    def test_preview_reads_only_available_articles_in_order_and_can_continue(self):
        self.infant_page.tags.add(Tag.objects.create(name='Z - Delete page?'))
        ids = [self.overview.slug, self.infant_page.slug, 'missing', f'page:{self.long_page.pk}']
        response = self._legacy_call('preview_pages', {'ids': ids})
        rows = json.loads(response['content'][0]['text'])['results']
        self.assertEqual(rows[0]['id'], self.overview.slug)
        self.assertIsNone(rows[0]['metadata']['next_start'])
        self.assertEqual(rows[1:3], [{'error': 'Page unavailable.'}] * 2)
        self.assertEqual(len(rows[3]['text']), 4000)
        rest = self._legacy_call('continue_page', {'id': rows[3]['id'], 'start': rows[3]['metadata']['next_start']})
        self.assertEqual(rows[3]['text'] + rest['structuredContent']['text'], self.long_page.content_md)
        for invalid in ([], ids * 3, [1]):
            self.assertTrue(self._legacy_call('preview_pages', {'ids': invalid})['isError'])

    def test_old_placeholders_preserve_checked_links_and_avoid_guessing(self):
        md = ('<strong>Pages listed in BOTH the categories  Bone and Infant-Child</strong>\n{category}\n'
              '<span><span>[tiki-download_file.php?fileId=1541]</span></span> PDF\n'
              '[Actual study](https://example.com/paper.pdf)\n'
              'Items in both categories Bone and Unknown are listed here:\n{category}')
        page = self._page('Old study', [self.bone, self.infant], 2019, content_md=md)
        text = self._legacy_call('fetch', {'id': page.slug})['structuredContent']['text']
        self.assertIn('https://wiki.example.com/tags/bone/?and=infant-child', text)
        self.assertIn('Legacy list unavailable', text)
        self.assertIn('Legacy file link unavailable', text)
        self.assertEqual(text.count('https://example.com/paper.pdf'), 1)
        self.assertNotIn('tiki-download_file', text)
        self.assertNotIn('{category}', text)
        page.refresh_from_db()
        self.assertEqual(page.content_md, md)

    def test_import_cleanup_keeps_link_labels_and_unrelated_urls(self):
        from wiki_api.legacy import clean_imports

        old = 'www.VitaminDWiki.com/tiki-download_file.php?fileId=1541'
        external = '[Study](https://example.org/tiki-download_file.php?fileId=1541)'
        text = clean_imports(
            f'[Paper]({old})\n<a href="{old}">Original title</a>\n{external}\n'
            '{category id="12+7" types="wiki" sort="created_desc"\n\none="y" showTitle="n"}\nNext section', [])
        self.assertIn('[Paper] [Legacy file link unavailable]', text)
        self.assertIn('Original title [Legacy file link unavailable]', text)
        self.assertIn(external, text)
        self.assertNotIn(old, text)
        self.assertNotIn('{category', text)
        self.assertNotIn('showTitle', text)
        self.assertIn('Next section', text)

    def test_previews_resume_after_size_cutoff(self):
        Page.objects.filter(pk=self.long_page.pk).update(content_md='研究' * 3000)
        args = {'ids': [self.long_page.slug] * 10}
        seen = 0
        while seen < 10:
            response = self._modern('tools/call', {'name': 'preview_pages', 'arguments': {**args, 'offset': seen}})
            self.assertLess(len(response.content), 150000)
            batch = json.loads(response.json()['result']['content'][0]['text'])
            self.assertTrue(batch['results'])
            self.assertLess(len(batch['results']), 10)
            seen += len(batch['results'])
            self.assertEqual(batch.get('next_offset'), seen if seen < 10 else None)
        self.assertEqual(seen, 10)

    @patch('wiki_api.queries.get_topic_index')
    def test_large_topic_continues_across_protocols_without_duplication(self, get_index):
        index = get_index.return_value
        index.tags_for_slugs.return_value = [self.bone]
        ids = list(range(1, 1061))
        index.ordered_page_ids.return_value = ids
        index.pages = {i: TopicPage(i, f'Full title {i}', f'/pages/study-{i}/', f'study-{i}', 1, None)
                       for i in ids}
        args = {'topics': ['bone'], 'limit': 1000, 'sort': 'recent'}
        result = self._legacy_call('topic_pages', args)
        self.assertNotIn('structuredContent', result)
        first = json.loads(result['content'][0]['text'])
        self.assertEqual((first['total'], first['next_offset'], len(first['results'])), (1060, 1000, 1000))
        response = self._modern('tools/call', {'name': 'topic_pages', 'arguments': {**args, 'offset': 1000}})
        last = json.loads(response.json()['result']['content'][0]['text'])
        self.assertNotIn('next_offset', last)
        self.assertEqual(first['results'] + last['results'],
                         [{'id': f'page:{i}', 'title': f'Full title {i}'} for i in ids])
        self.assertEqual(last['sort'], 'recent')

        detailed = self._legacy_call('topic_pages', {**args, 'detail': 'full'})
        entries = json.loads(detailed['content'][0]['text'])
        self.assertEqual(entries['next_offset'], len(entries['results']))
        self.assertIn('url', entries['results'][0])
        self.assertIn('updated', entries['results'][0])
        self.assertIn('type', entries['results'][0])
        self.assertTrue(self._legacy_call('topic_pages', {**args, 'detail': 'invalid'})['isError'])

        # Escaped, non-ASCII titles cost more on the wire. Never split a title or skip rows.
        title = '研究 "D" ' * 25
        index.pages = {i: TopicPage(i, title, '', '', 1, None) for i in ids}
        response = self._modern('tools/call', {'name': 'topic_pages', 'arguments': {**args, 'offset': 70}})
        self.assertLess(len(response.content), 150000)
        batch = json.loads(response.json()['result']['content'][0]['text'])
        self.assertEqual(batch['results'][0], {'id': 'page:71', 'title': title})
        self.assertLess(len(batch['results']), 990)
        self.assertEqual(batch['next_offset'], 70 + len(batch['results']))

    def test_compact_ids_fetch_continue_and_respect_publication_status(self):
        result = self._legacy_call('topic_pages', {'topics': ['bone'], 'limit': 201})
        listing = json.loads(result['content'][0]['text'])
        ref = next(row['id'] for row in listing['results'] if row['title'] == self.long_page.title)
        page = self._legacy_call('fetch', {'id': ref})['structuredContent']
        self.assertEqual(page['id'], self.long_page.slug)
        self.assertTrue(page['url'].endswith(f'/pages/{self.long_page.slug}/'))
        rest = self._legacy_call('continue_page', {'id': ref, 'start': page['metadata']['next_start']})
        self.assertEqual(len(rest['structuredContent']['text']), 500)
        Page.objects.filter(pk=self.long_page.pk).update(status='draft')
        self.assertTrue(self._legacy_call('fetch', {'id': ref})['isError'])

    def test_tool_mistakes_are_tool_errors_the_model_can_read(self):
        cases = [
            ('fetch', {'id': 'no-such-page'}, 'No published page'),
            ('fetch', {}, 'missing argument(s): id'),
            ('fetch', {'id': 'x', 'extra': 1}, 'unknown argument(s): extra'),
            ('topic_pages', {'topics': 'bone'}, 'topics must be a list of strings'),
            ('topic_pages', {'topics': ['nope']}, 'Unknown tag'),
            ('topic_pages', {'topics': ['bone'], 'sort': 'oldest'}, 'sort must be one of'),
            ('recent_pages', {'limit': 0}, 'limit must be between'),
            ('continue_page', {'id': self.overview.slug, 'start': 10 ** 6}, 'start must be between'),
        ]
        for name, arguments, message in cases:
            result = self._legacy_call(name, arguments)
            self.assertTrue(result['isError'], (name, arguments))
            self.assertIn(message, result['content'][0]['text'], (name, arguments))

    def test_unknown_tool_is_a_protocol_error(self):
        data = self._legacy('tools/call', {'name': 'delete_everything', 'arguments': {}}).json()
        self.assertEqual(data['error']['code'], -32602)

    def test_unknown_method(self):
        data = self._legacy('resources/list').json()
        self.assertEqual(data['error']['code'], -32601)

    def test_legacy_request_with_an_unsupported_version_header(self):
        response = self._legacy('tools/list', HTTP_MCP_PROTOCOL_VERSION='2024-11-05')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error']['code'], -32022)

    # --- modern (2026-07-28) clients --------------------------------------------------------

    def _modern(self, method, params=None, meta=MODERN_META, headers=None):
        message = {'jsonrpc': '2.0', 'id': 7, 'method': method, 'params': {**(params or {}), '_meta': meta}}
        sent = {'HTTP_MCP_PROTOCOL_VERSION': MODERN_VERSION, 'HTTP_MCP_METHOD': method}
        if method == 'tools/call':
            sent['HTTP_MCP_NAME'] = (params or {}).get('name')
        sent.update(headers or {})
        return self._post(message, **{k: v for k, v in sent.items() if v is not None})

    def test_server_discover(self):
        response = self._modern('server/discover')
        self.assertEqual(response.status_code, 200)
        result = response.json()['result']
        self.assertEqual(result['resultType'], 'complete')
        self.assertIn(MODERN_VERSION, result['supportedVersions'])
        self.assertEqual(result['capabilities'], {'tools': {}})
        self.assertEqual(result['cacheScope'], 'public')
        self.assertGreater(result['ttlMs'], 0)
        self.assertEqual(result['_meta']['io.modelcontextprotocol/serverInfo']['name'], 'vitamindwiki')
        self.assertIn('VitaminDWiki', result['instructions'])

    def test_modern_tools_list_and_call(self):
        listed = self._modern('tools/list').json()['result']
        self.assertEqual(listed['resultType'], 'complete')
        self.assertEqual(len(listed['tools']), len(TOOLS))
        self.assertIn('ttlMs', listed)

        called = self._modern('tools/call', {'name': 'topic_pages', 'arguments': {'topics': ['bone']}}).json()['result']
        self.assertEqual(called['resultType'], 'complete')
        self.assertFalse(called['isError'])
        self.assertEqual(called['structuredContent']['total'], 3)

    def test_base64_encoded_tool_name_header(self):
        encoded = '=?base64?' + base64.b64encode(b'recent_pages').decode() + '?='
        response = self._modern('tools/call', {'name': 'recent_pages', 'arguments': {}},
                                headers={'HTTP_MCP_NAME': encoded})
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()['result']['isError'])

    def test_missing_or_mismatched_headers(self):
        cases = [
            {'HTTP_MCP_METHOD': None},
            {'HTTP_MCP_PROTOCOL_VERSION': None},
            {'HTTP_MCP_METHOD': 'tools/call'},
            {'HTTP_MCP_NAME': 'fetch'},
        ]
        for headers in cases:
            message = {'jsonrpc': '2.0', 'id': 7, 'method': 'tools/call',
                       'params': {'name': 'recent_pages', 'arguments': {}, '_meta': MODERN_META}}
            sent = {'HTTP_MCP_PROTOCOL_VERSION': MODERN_VERSION, 'HTTP_MCP_METHOD': 'tools/call',
                    'HTTP_MCP_NAME': 'recent_pages', **headers}
            if headers.get('HTTP_MCP_METHOD') == 'tools/call':
                message['method'] = 'tools/list'
            response = self._post(message, **{k: v for k, v in sent.items() if v is not None})
            self.assertEqual(response.status_code, 400, headers)
            self.assertEqual(response.json()['error']['code'], -32020, headers)

    def test_unsupported_modern_version(self):
        meta = {**MODERN_META, 'io.modelcontextprotocol/protocolVersion': '2099-01-01'}
        response = self._modern('tools/list', meta=meta, headers={'HTTP_MCP_PROTOCOL_VERSION': '2099-01-01'})
        self.assertEqual(response.status_code, 400)
        error = response.json()['error']
        self.assertEqual(error['code'], -32022)
        self.assertEqual(error['data']['requested'], '2099-01-01')
        self.assertIn(MODERN_VERSION, error['data']['supported'])

    def test_missing_client_capabilities(self):
        meta = {'io.modelcontextprotocol/protocolVersion': MODERN_VERSION}
        response = self._modern('tools/list', meta=meta)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error']['code'], -32602)

    def test_modern_unknown_method_is_404(self):
        response = self._modern('ping')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json()['error']['code'], -32601)

    # --- HTTP edges ---------------------------------------------------------------------

    def test_get_and_delete_are_not_allowed(self):
        for response in (self.client.get('/mcp'), self.client.delete('/mcp')):
            self.assertEqual(response.status_code, 405)
            self.assertEqual(response['Allow'], 'POST')

    def test_origin_checked(self):
        blocked = self._legacy('ping', HTTP_ORIGIN='https://evil.example.com')
        self.assertEqual(blocked.status_code, 403)
        allowed = self._legacy('ping', HTTP_ORIGIN='http://localhost:6274')
        self.assertEqual(allowed.status_code, 200)

    def test_bad_json_and_batches(self):
        response = self._post('{not json')
        self.assertEqual((response.status_code, response.json()['error']['code']), (400, -32700))
        response = self._post([{'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}])
        self.assertEqual((response.status_code, response.json()['error']['code']), (400, -32600))

    def test_trailing_slash_also_works(self):
        self.assertEqual(self._post({'jsonrpc': '2.0', 'id': 1, 'method': 'ping'}, path='/mcp/').status_code, 200)

    def test_instructions_put_the_essentials_first(self):
        first = instructions()[:512]
        for phrase in ('VitaminDWiki', 'URL for every claim', 'overview', 'not medical advice'):
            self.assertIn(phrase, first)
