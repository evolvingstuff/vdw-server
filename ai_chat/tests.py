import json
from datetime import timedelta
from unittest.mock import patch

from django.test import TestCase, override_settings
from django.utils import timezone

from pages.models import Page
from tags.services import reset_topic_index

from . import usage
from .models import ChatSettings, UsageCount, UsageSalt, UsageVisitor, clear_chat_settings_cache, get_chat_settings

CHAT_ORIGIN = 'https://chat.example.com'
CHAT_HOST = 'chat.example.com'


@override_settings(
    ALLOWED_HOSTS=['*'],
    TOPIC_INDEX_BACKGROUND_REFRESH=False,
    SITE_BASE_URL='https://wiki.example.com',
    CHAT_ORIGIN=CHAT_ORIGIN,
    CHAT_EMBED_ORIGINS=['https://wiki.example.com'],
    PLAUSIBLE_EVENTS_DOMAIN='',
)
class ChatTestCase(TestCase):
    def setUp(self):
        reset_topic_index()
        self.addCleanup(reset_topic_index)
        clear_chat_settings_cache()
        self.addCleanup(clear_chat_settings_cache)
        usage._salt_cache.clear()  # the day's salt is cached per process; each test has a fresh database
        for target in ('pages.signals.index_page', 'pages.signals.remove_page_from_search'):
            patcher = patch(target)
            patcher.start()
            self.addCleanup(patcher.stop)

    def chat_get(self, path):
        return self.client.get(path, HTTP_HOST=CHAT_HOST)

    def call_tool(self, payload):
        return self.client.post('/tool', data=json.dumps(payload), content_type='application/json', HTTP_HOST=CHAT_HOST)


class ChatSubdomainTests(ChatTestCase):
    def test_app_page_is_locked_down_and_frameable_only_by_the_wiki(self):
        response = self.chat_get('/')

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'ai_chat/chat.js')
        policy = response['Content-Security-Policy']
        self.assertIn("script-src 'self'", policy)
        self.assertIn("default-src 'none'", policy)
        self.assertIn('frame-ancestors https://wiki.example.com', policy)
        self.assertIn('https://api.anthropic.com', policy)
        self.assertNotIn('X-Frame-Options', response)
        self.assertNotIn('<script>', response.content.decode())  # no inline scripts: the policy would block them

    def test_chat_subdomain_sets_no_cookies_and_serves_no_wiki_pages(self):
        self.assertEqual(self.chat_get('/').cookies, {})
        for path in ('/pages/', '/admin/', '/api/search/?q=x', '/mcp', '/use-with-ai/'):
            self.assertEqual(self.chat_get(path).status_code, 404, path)

    def test_wiki_host_does_not_serve_the_chat_app(self):
        self.assertEqual(self.client.get('/config.json').status_code, 404)
        # There it is an ordinary unknown address (redirected to /tool/, which is no page).
        tool = self.client.post('/tool', data='{}', content_type='application/json', follow=True)
        self.assertEqual(tool.status_code, 404)

    def test_config_has_instructions_tools_and_origins(self):
        config = self.chat_get('/config.json').json()

        self.assertTrue(config['enabled'])
        self.assertEqual(config['wiki_origin'], 'https://wiki.example.com')
        self.assertEqual(config['embed_origins'], ['https://wiki.example.com'])
        self.assertEqual(
            [tool['name'] for tool in config['tools']],
            ['search', 'fetch', 'continue_page', 'find_topics', 'topic_pages', 'recent_pages',
             'preview_pages', 'list_pdfs', 'read_pdf'],
        )
        self.assertEqual(config['tools'][0]['parameters']['required'], ['query'])
        self.assertIn('Answer from VitaminDWiki pages first', config['instructions'])  # the default strictness
        self.assertIn('do not give anyone a personal dose', config['instructions'])

    def test_tool_reads_a_page(self):
        Page.objects.create(title='Asthma overview', slug='asthma-overview', content_md='Vitamin D and asthma.', status='published')

        response = self.call_tool({'name': 'fetch', 'arguments': {'id': 'asthma-overview'}})

        result = response.json()
        self.assertFalse(result['is_error'])
        page = json.loads(result['text'])
        self.assertEqual(page['title'], 'Asthma overview')
        self.assertEqual(page['url'], 'https://wiki.example.com/pages/asthma-overview/')
        self.assertIn('Vitamin D and asthma.', page['text'])

    @patch('wiki_api.pdfs._pages', return_value=['Paper text'])
    def test_chat_can_list_and_read_pdf_attachments(self, pages):
        url = 'https://d378j1rmrlek7x.cloudfront.net/attachments/pdf/study.pdf'
        article = Page.objects.create(title='Article', status='published', content_md=f'[paper]({url})')
        args = {'id': article.slug}
        listing = self.call_tool({'name': 'list_pdfs', 'arguments': args}).json()
        args['pdf_id'] = json.loads(listing['text'])['results'][0]['pdf_id']
        response = self.call_tool({'name': 'read_pdf', 'arguments': args}).json()
        self.assertFalse(response['is_error'])
        self.assertEqual(json.loads(response['text'])['pages'], [{'page': 1, 'text': 'Paper text'}])
        pages.assert_called_once()

    def test_tool_mistakes_come_back_as_errors_the_model_can_read(self):
        missing = self.call_tool({'name': 'fetch', 'arguments': {'id': 'no-such-page'}}).json()
        self.assertTrue(missing['is_error'])
        self.assertIn('No published page', missing['text'])

        unknown = self.call_tool({'name': 'delete_everything', 'arguments': {}}).json()
        self.assertTrue(unknown['is_error'])
        self.assertIn('Unknown tool', unknown['text'])

        bad_arguments = self.call_tool({'name': 'search', 'arguments': {}}).json()
        self.assertTrue(bad_arguments['is_error'])

    def test_tool_rejects_bad_requests(self):
        self.assertEqual(self.chat_get('/tool').status_code, 405)
        not_json = self.client.post('/tool', data='nope', content_type='application/json', HTTP_HOST=CHAT_HOST)
        self.assertEqual(not_json.status_code, 400)
        too_large = self.call_tool({'name': 'search', 'arguments': {'query': 'x' * 20000}})
        self.assertEqual(too_large.status_code, 413)


class ChatSettingsTests(ChatTestCase):
    def test_strictness_and_extra_instructions_reach_the_assistant(self):
        chat_settings = get_chat_settings()
        chat_settings.strictness = ChatSettings.WIKI_ONLY
        chat_settings.extra_instructions = 'Mention that official limits differ by country.'
        chat_settings.save()

        instructions = self.chat_get('/config.json').json()['instructions']

        self.assertIn('Answer only from VitaminDWiki pages', instructions)
        self.assertNotIn('Answer from VitaminDWiki pages first', instructions)
        self.assertIn('official limits differ by country', instructions)

    def test_there_is_only_ever_one_settings_record(self):
        get_chat_settings()
        ChatSettings(strictness=ChatSettings.OPEN).save()

        self.assertEqual(ChatSettings.objects.count(), 1)
        self.assertEqual(get_chat_settings().strictness, ChatSettings.OPEN)


class ChatButtonTests(ChatTestCase):
    def test_wiki_pages_show_the_chat_button(self):
        response = self.client.get('/tags/')

        self.assertContains(response, 'id="ai-chat-toggle"')
        self.assertContains(response, f'data-origin="{CHAT_ORIGIN}"')

    def test_button_is_hidden_when_switched_off_in_the_admin(self):
        chat_settings = get_chat_settings()
        chat_settings.enabled = False
        chat_settings.save()

        self.assertNotContains(self.client.get('/tags/'), 'ai-chat-toggle')
        self.assertFalse(self.chat_get('/config.json').json()['enabled'])

    @override_settings(CHAT_ORIGIN='')
    def test_button_is_hidden_when_no_chat_subdomain_is_set_up(self):
        self.assertNotContains(self.client.get('/tags/'), 'ai-chat-toggle')


class UsageTests(ChatTestCase):
    def counts(self):
        return {row.event: row.count for row in UsageCount.objects.all()}

    def send_event(self, payload, **extra):
        return self.client.post('/event', data=json.dumps(payload), content_type='application/json', HTTP_HOST=CHAT_HOST, **extra)

    def test_questions_and_key_setups_are_counted_per_provider(self):
        self.assertEqual(self.send_event({'event': 'setup', 'provider': 'openai'}).status_code, 204)
        self.send_event({'event': 'question', 'provider': 'openai'})
        self.send_event({'event': 'question', 'provider': 'openai'})
        self.send_event({'event': 'question', 'provider': 'gemini'})

        self.assertEqual(self.counts(), {
            'chat.setup.openai': 1,
            'chat.question.openai': 2,
            'chat.question.gemini': 1,
            'chat.people_asked': 1,  # three questions, one person
        })

    def test_people_are_counted_once_a_day_each(self):
        for address in ('203.0.113.5', '203.0.113.5', '203.0.113.9'):
            self.send_event({'event': 'question', 'provider': 'anthropic'}, HTTP_X_REAL_IP=address)

        self.assertEqual(self.counts()['chat.people_asked'], 2)
        self.assertEqual(self.counts()['chat.question.anthropic'], 3)

    def test_no_address_is_stored_and_old_visitors_are_deleted(self):
        yesterday = timezone.localdate() - timedelta(days=1)
        UsageVisitor.objects.create(date=yesterday, kind='chat.people_asked', visitor='old')
        UsageSalt.objects.create(date=yesterday, salt='old')

        self.send_event({'event': 'question', 'provider': 'openai'}, HTTP_X_REAL_IP='203.0.113.5')

        visitor = UsageVisitor.objects.get()
        self.assertEqual(visitor.date, timezone.localdate())
        self.assertNotIn('203.0.113.5', visitor.visitor)
        self.assertEqual(UsageSalt.objects.count(), 1)

    def test_unknown_events_and_providers_are_rejected(self):
        self.assertEqual(self.send_event({'event': 'question', 'provider': 'skynet'}).status_code, 400)
        self.assertEqual(self.send_event({'event': 'hack', 'provider': 'openai'}).status_code, 400)
        self.assertEqual(self.send_event(['question']).status_code, 400)
        self.assertEqual(self.counts(), {})

    def test_opening_the_chat_in_a_frame_counts_a_person_but_a_crawler_does_not(self):
        self.chat_get('/')
        self.assertEqual(self.counts(), {})

        self.client.get('/', HTTP_HOST=CHAT_HOST, HTTP_SEC_FETCH_DEST='iframe')
        self.client.get('/', HTTP_HOST=CHAT_HOST, HTTP_SEC_FETCH_DEST='iframe')
        self.assertEqual(self.counts(), {'chat.people_opened': 1})

    def test_chat_tool_calls_are_counted(self):
        self.call_tool({'name': 'find_topics', 'arguments': {}})
        self.call_tool({'name': 'find_topics', 'arguments': {}})

        self.assertEqual(self.counts(), {'chat.lookup': 2})

    def test_connector_use_is_counted_by_app(self):
        def mcp(method, params, agent):
            return self.client.post(
                '/mcp', data=json.dumps({'jsonrpc': '2.0', 'id': 1, 'method': method, 'params': params}),
                content_type='application/json', HTTP_USER_AGENT=agent,
            )

        mcp('initialize', {'protocolVersion': '2025-06-18'}, 'openai-mcp/1.0')
        mcp('tools/call', {'name': 'find_topics', 'arguments': {}}, 'openai-mcp/1.0')
        mcp('tools/call', {'name': 'find_topics', 'arguments': {}}, 'Claude-User')
        mcp('tools/list', {}, 'Claude-User')
        mcp('tools/call', {'name': 'find_topics', 'arguments': {}}, 'curl/8')

        self.assertEqual(self.counts(), {
            'connector.connect.chatgpt': 1,
            'connector.lookup.chatgpt': 1,
            'connector.lookup.claude': 1,
            'connector.lookup.other': 1,
        })

    def test_a_counting_failure_does_not_break_the_request(self):
        with patch('ai_chat.usage._add_one', side_effect=RuntimeError('database is locked')):
            with self.assertLogs('ai_chat.usage', level='ERROR'):
                response = self.call_tool({'name': 'find_topics', 'arguments': {}})

        self.assertFalse(response.json()['is_error'])

    def test_admin_usage_page_shows_the_counts(self):
        from django.contrib.auth import get_user_model
        admin_user = get_user_model().objects.create_superuser('usage-admin', 'admin@example.com', 'test-password')
        self.client.force_login(admin_user)
        UsageCount.objects.create(date=timezone.localdate(), event='chat.question.openai', count=7)
        UsageCount.objects.create(date=timezone.localdate() - timedelta(days=2), event='chat.question.openai', count=5)

        response = self.client.get('/admin/ai_chat/usagecount/')

        self.assertContains(response, 'Questions: OpenAI')
        self.assertContains(response, '<strong>12</strong>', html=True)
        self.assertContains(response, '<td>7</td>', html=True)


    @override_settings(PLAUSIBLE_EVENTS_DOMAIN='wiki.example.com')
    def test_chat_events_are_passed_on_to_plausible_as_the_visitor(self):
        with patch('ai_chat.usage.threading.Thread') as thread:
            self.send_event(
                {'event': 'question', 'provider': 'openai'},
                HTTP_X_REAL_IP='203.0.113.5', HTTP_USER_AGENT='Mozilla/5.0 Firefox',
            )

        body, headers = thread.call_args.kwargs['args']
        self.assertEqual(json.loads(body), {
            'name': 'AI chat question',
            'domain': 'wiki.example.com',
            'url': 'https://wiki.example.com/ai-chat',
            'props': {'provider': 'openai'},
        })
        self.assertEqual(headers['X-Forwarded-For'], '203.0.113.5')
        self.assertEqual(headers['User-Agent'], 'Mozilla/5.0 Firefox')
        thread.return_value.start.assert_called_once()

    @override_settings(PLAUSIBLE_EVENTS_DOMAIN='')
    def test_nothing_goes_to_plausible_when_it_is_off(self):
        with patch('ai_chat.usage.threading.Thread') as thread:
            self.send_event({'event': 'question', 'provider': 'openai'}, HTTP_USER_AGENT='Mozilla/5.0 Firefox')

        thread.assert_not_called()

    @override_settings(PLAUSIBLE_EVENTS_DOMAIN='wiki.example.com')
    def test_a_plausible_failure_is_only_logged(self):
        with patch('ai_chat.usage.urllib.request.urlopen', side_effect=OSError('no network')):
            with self.assertLogs('ai_chat.usage', level='WARNING'):
                usage._post_to_plausible(b'{}', {'User-Agent': 'x'})
