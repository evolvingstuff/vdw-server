"""Offline UI smoke test. Run with Python and Playwright Chromium installed.

    .venv/bin/python tests/mobile_reading.py

Set CHROMIUM_EXECUTABLE to use a particular installed Chromium build.
"""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import django
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'vdw_server.settings')
django.setup()

from django.template.loader import render_to_string
from pages.views import prepare_content_html

ORIGIN = 'https://wiki.test'
BODY = """
<h2>First section</h2><ul><li>One</li><li>Two</li></ul>
<img src="/chart.svg" width="1200" height="600" style="width:1200px;height:600px">
<table><tr>""" + '<td>Measurement</td>' * 12 + """</tr></table>
<p style="margin-bottom:100vh">Content before target</p>
<h2>First section</h2>
<p style="margin-bottom:100vh">Second heading</p>
<h3>First section 2</h3>
<h3 id="saved-link">Existing bookmark</h3>
<p style="margin-bottom:100vh">Last paragraph</p>
"""


def article(body, title="Vitamin D research and studies", chat=True, updated=None):
    return render_to_string('pages/page_detail.html', {
        'page': SimpleNamespace(
            title=title, content_html=prepare_content_html(body), content_md='', status='published',
            created_date=datetime(2020, 9, 20, 16, tzinfo=timezone.utc),
            public_modified_date=updated or datetime(2024, 6, 1, 16, tzinfo=timezone.utc),
        ),
        'canonical_url': ORIGIN + '/article',
        'ai_chat_origin': 'https://chat.test' if chat else '',
    })


def offline_page(browser, *, phone=False):
    viewport = {'width': 320, 'height': 568} if phone else {'width': 390, 'height': 844}
    page = browser.new_page(reduced_motion='reduce', viewport=viewport, is_mobile=phone, has_touch=phone)
    page.set_default_timeout(3500)
    assets = ROOT / 'pages/static/pages'
    files = {f'/static/pages/{path.relative_to(assets)}': path for path in assets.rglob('*') if path.is_file()}

    def route_request(route):
        path = route.request.url.removeprefix(ORIGIN).split('?')[0]
        if path in files:
            route.fulfill(path=files[path])
        elif path == '/chart.svg':
            route.fulfill(content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1200 600"/>')
        else:
            route.abort()

    page.route('**/*', route_request)
    return page


def check_reader_events(page):
    # The real network script is blocked. Inspect only the site's local Plausible queue.
    page.goto(ORIGIN + '/pages/first/?q=private&utm_source=email#heading')
    payload = page.evaluate("""() => plausible.o.transformRequest({
        u: location.href, r: 'https://example.org/?q=private',
        p: {url: 'https://doi.org/10.1000/example?token=secret#heading'}
    })""")
    assert payload == {'u': ORIGIN + '/pages/first/?utm_source=email',
                       'r': 'https://example.org/', 'p': {'url': 'https://doi.org/10.1000/example'}}
    assert page.evaluate('!plausible.q')
    page.evaluate("""() => {
        // Prevent navigation after our handler runs. Insert links after page load as
        // the archive cleanup script does when it recognizes a bare DOI.
        for (const event of ['click', 'auxclick']) {
            document.addEventListener(event, e => e.preventDefault());
        }
        window.follow = (href, type = 'click', button = 0, container = '.markdown-content') => {
            const link = document.createElement('a');
            link.href = href;
            link.innerHTML = '<b>private</b>';
            document.querySelector(container).appendChild(link);
            link.firstChild.dispatchEvent(new MouseEvent(type, {bubbles: true, cancelable: true, button}));
        };
        follow('/pages/second/?q=private');
        follow('https://doi.org/10.1000/example#section', 'auxclick', 1);
        follow('https://pubmed.ncbi.nlm.nih.gov/1234/');
        follow('https://hlahore.substack.com/');
        follow('/pages/first');
        follow('#heading');
        follow('/pages/recent/');
        follow('/pages/second/preview/');
        follow('https://doi.org.example.org/10.1000/abc');
        follow('https://pubmed.ncbi.nlm.nih.gov/?term=private');
        follow('/pages/other/', 'auxclick', 2);
        follow('/pages/other/', 'click', 0, '.post-footer');
        follow('https://other.substack.com/');
    }""")
    assert page.evaluate('plausible.q.map(args => Array.from(args))') == [
        [name, {'interactive': False}] for name in
        ('Article link clicked', 'Research link clicked', 'Research link clicked', 'Newsletter link clicked')
    ]
    page.evaluate("() => { window.plausible = undefined; follow('/pages/second/'); }")
    print('Reader actions and analytics privacy passed')


def check_article_actions(page):
    url = ORIGIN + '/article'
    page.goto('about:blank')  # Start with an empty event queue after the chat check.
    page.goto(url + '#saved-link')
    page.evaluate("""() => {
        window.scrollTo(0, 0);
        Object.defineProperty(navigator, 'clipboard', {value: {
            writeText: async value => { window.copied = value; }
        }});
        navigator.share = async data => { window.shared = data; };
        window.print = () => { window.printRequested = true; };
    }""")
    page.click('[data-share]')
    assert page.evaluate('shared') == {'title': 'Vitamin D research and studies', 'url': url}
    page.click('[data-cite]')
    citation = page.evaluate('copied')
    assert citation == '“Vitamin D research and studies” Created Sep 2020, updated Jun 2024.\n' + url
    page.click('[data-print]')
    assert page.evaluate('printRequested')

    dialog = page.locator('dialog.article-share')
    page.evaluate("() => { navigator.share = async () => { throw new DOMException('Cancelled', 'AbortError'); }; }")
    page.click('[data-share]')
    assert not dialog.is_visible()
    page.evaluate('navigator.share = undefined')
    page.locator('[data-share]').press('Enter')
    assert dialog.locator('textarea').input_value() == url
    assert dialog.locator('a').get_attribute('href').endswith('&body=https%3A%2F%2Fwiki.test%2Farticle')
    dialog.locator('[data-copy-link]').click()
    assert page.evaluate('copied') == url
    page.keyboard.press('Escape')
    assert page.locator('[data-share]').evaluate('e => document.activeElement === e')
    page.evaluate("() => { navigator.clipboard.writeText = async () => { throw new Error('blocked'); }; }")
    page.click('[data-cite]')
    assert dialog.locator('textarea').input_value() == citation
    assert dialog.locator('textarea').evaluate('e => e.selectionEnd - e.selectionStart === e.value.length')
    assert not dialog.locator('a').is_visible()
    dialog.get_by_role('button', name='Close').click()
    page.click('[data-share]')
    dialog.locator('[data-copy-link]').click()
    assert dialog.locator('textarea').input_value() == url
    assert dialog.locator('[role=status]').inner_text() == 'Select and copy the text above.'
    page.keyboard.press('Escape')
    assert page.evaluate('plausible.q.map(args => Array.from(args))') == [['Citation copied', {'interactive': False}]]

    page.emulate_media(media='print')
    assert not page.locator('.article-actions').is_visible()
    assert not page.locator('.reading-tools').is_visible()
    assert page.locator('.print-page-url').inner_text().endswith(url)
    assert page.locator('table').evaluate('e => e.scrollWidth <= e.parentElement.clientWidth + 1')
    assert page.locator('article img').evaluate("""e =>
        e.getBoundingClientRect().right <= e.closest('.markdown-content').getBoundingClientRect().right
    """)
    page.emulate_media(media='screen')
    print('Sharing, clipboard fallback and print passed')


def check_rich_citation(browser):
    page = offline_page(browser)
    title = 'D & K <example>'
    rendered = article(BODY, title=title, updated=datetime(2020, 9, 28, 16, tzinfo=timezone.utc))
    page.route(ORIGIN + '/article', lambda r: r.fulfill(content_type='text/html', body=rendered))
    page.goto(ORIGIN + '/article#saved-link')
    page.evaluate("""() => {
        Object.defineProperty(navigator, 'clipboard', {value: {
            write: async ([item]) => {
                const text = await (await item.getType('text/plain')).text();
                const html = await (await item.getType('text/html')).text();
                window.rich = {text, html};
            },
            writeText: async value => { window.plain = value; }
        }});
    }""")
    page.click('[data-cite]')
    page.wait_for_function('!!window.rich')
    expected = f'“{title}” Created Sep 2020.\n{ORIGIN}/article'
    assert page.evaluate('rich.text') == expected
    assert page.evaluate('rich.html') == (
        '<strong>“D &amp; K &lt;example&gt;”</strong> Created Sep 2020.<br>'
        f'<a href="{ORIGIN}/article">{ORIGIN}/article</a>'
    )
    assert page.evaluate('window.plain === undefined')
    page.evaluate("() => { navigator.clipboard.write = async () => { throw new Error('plain text only'); }; }")
    page.click('[data-cite]')
    assert page.evaluate('plain') == expected
    page.close()
    print('Formatted citation, same-month dates and plain-text fallback passed')


def check_chart_layout(browser):
    page = offline_page(browser)
    url = 'https://d378j1rmrlek7x.cloudfront.net/attachments/jpg/gominak-2012.jpg'
    rendered = article(f'<img src="{url}" width="600"><p id="after-chart">Following text</p>')
    page.route(ORIGIN + '/chart-test', lambda r: r.fulfill(content_type='text/html', body=rendered))
    pending = []
    page.route(url, lambda r: pending.append(r))
    for width in (390, 1280):
        page.set_viewport_size({'width': width, 'height': 800})
        page.goto(ORIGIN + '/chart-test', wait_until='domcontentloaded')
        chart = page.locator('.markdown-content img')
        before = page.locator('#after-chart').bounding_box()['y']
        box = chart.bounding_box()
        assert box['width'] <= min(600, width) and box['height'] > 150, box
        pending.pop().fulfill(content_type='image/svg+xml',
                              body='<svg xmlns="http://www.w3.org/2000/svg" width="744" height="494"/>')
        chart.evaluate('img => img.decode()')
        assert abs(page.locator('#after-chart').bounding_box()['y'] - before) < 1
    page.close()
    print('Chart space reserved before download')


def check_responsive_images(browser):
    page = offline_page(browser)
    original = 'https://d378j1rmrlek7x.cloudfront.net/attachments/jpg/gominak-2012.jpg'
    small = '/static/pages/images/responsive/test.jpg'
    with patch('pages.article_images.available_variants', return_value={'test': {480: 'test.jpg'}}), \
            patch('pages.article_images.variant_id', return_value='test'):
        html = article(f'<img src="{original}" alt="Chart">')
    page.route(ORIGIN + '/responsive', lambda route: route.fulfill(content_type='text/html', body=html))
    page.route(original, lambda route: route.fulfill(content_type='image/svg+xml',
               body='<svg xmlns="http://www.w3.org/2000/svg" width="744" height="494"/>'))
    page.route(ORIGIN + small, lambda route: route.fulfill(content_type='image/svg+xml',
               body='<svg xmlns="http://www.w3.org/2000/svg" width="480" height="319"/>'))
    page.goto(ORIGIN + '/responsive')
    chart = page.get_by_role('img', name='Chart')
    assert chart.evaluate('img => img.currentSrc') == ORIGIN + small
    assert chart.evaluate('img => img.closest("a").href') == original
    # A distinct URL prevents the browser from reusing the successfully decoded copy.
    missing = small.replace('test.jpg', 'missing.jpg')
    page.route(ORIGIN + '/missing-variant', lambda route: route.fulfill(
        content_type='text/html', body=html.replace(small, missing)))
    page.route(ORIGIN + missing, lambda route: route.fulfill(status=404, body='Not found'))
    with page.expect_request(ORIGIN + missing):
        page.goto(ORIGIN + '/missing-variant')
    page.wait_for_function("""() => {
        const img = document.querySelector('img[alt="Chart"]');
        return img.complete && img.naturalWidth > 0 && img.currentSrc === img.src;
    }""")
    assert chart.evaluate('img => img.currentSrc') == original
    page.close()
    print('Responsive chart selection, original link and failure fallback passed')


def check_chat_keyboard(browser):
    """Simulate a keyboard that resizes and pans only the top-level visual viewport."""
    page = offline_page(browser, phone=True)
    errors = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    chat = 'https://chat.test'
    provider = 'https://api.anthropic.com/v1/models'
    wiki_html = article(BODY)
    chat_html = render_to_string('ai_chat/app.html')

    def offline(route):
        url = route.request.url.split('?')[0]
        if url == ORIGIN + '/article':
            route.fulfill(content_type='text/html', body=wiki_html)
        elif url == chat + '/':
            route.fulfill(content_type='text/html', body=chat_html)
        elif url == chat + '/config.json':
            route.fulfill(json={'enabled': True, 'embed_origins': [ORIGIN], 'tools': [], 'instructions': ''})
        elif url in (chat + '/static/ai_chat/chat.js', chat + '/static/ai_chat/chat.css'):
            route.fulfill(path=ROOT / 'ai_chat/static/ai_chat' / url.rsplit('/', 1)[1])
        elif url == provider:
            route.fulfill(json={'data': [{'id': 'test-model'}]}, headers={'Access-Control-Allow-Origin': chat})
        else:
            route.fallback()

    page.route('**/*', offline)
    page.goto(ORIGIN + '/article')
    page.tap('#ai-chat-toggle')
    frame = page.frame_locator('#ai-chat-panel iframe')
    key = frame.locator('#key')
    question = frame.locator('#input')
    hide = frame.locator('#hide-keyboard')
    key.wait_for()
    assert key.evaluate('e => e !== document.activeElement')

    def keyboard(height, top=0):
        page.evaluate("""([height, top]) => {
            Object.defineProperties(visualViewport, {
                height: {configurable: true, value: height},
                offsetTop: {configurable: true, value: top},
            });
            visualViewport.dispatchEvent(new Event('resize'));
            visualViewport.dispatchEvent(new Event('scroll'));
        }""", [height, top])
        box = page.locator('#ai-chat-panel').bounding_box()
        assert abs(box['y'] - top) < 1 and abs(box['height'] - height) < 1, box

    def visible_above_keyboard(locator, top, height):
        box = locator.bounding_box()
        assert top <= box['y'] and box['y'] + box['height'] <= top + height, box
        assert box['x'] >= 0 and box['x'] + box['width'] <= 320, box

    key.tap()
    key.fill('offline-placeholder')
    keyboard(241, 55)
    key.evaluate("""e => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))))""")
    visible_above_keyboard(key, 55, 241)
    visible_above_keyboard(hide, 55, 241)
    hide.tap()
    assert key.evaluate('e => e !== document.activeElement')
    assert key.input_value() == 'offline-placeholder'
    keyboard(568)
    frame.locator('#save').tap()
    question.wait_for()
    assert question.evaluate('e => e !== document.activeElement')
    question.tap()
    question.fill('Keep this unsent question')
    keyboard(222, 36)
    for field in (question, frame.locator('#send'), hide, frame.locator('#close')):
        visible_above_keyboard(field, 36, 222)
    # A horizontal gesture must leave editing alone, a downward swipe should dismiss.
    frame.locator('#messages').evaluate("""area => {
        function swipe(x, y) {
            const point = (clientX, clientY) => new Touch({identifier: 1, target: area, clientX, clientY});
            area.dispatchEvent(new TouchEvent('touchstart', {bubbles:true, touches:[point(30,30)]}));
            area.dispatchEvent(new TouchEvent('touchend', {bubbles:true, changedTouches:[point(x,y)]}));
        }
        swipe(160, 40);
        if (document.activeElement.id !== 'input') throw Error('Lost focus during horizontal swipe');
        swipe(32, 115);
    }""")
    assert question.evaluate('e => e !== document.activeElement')
    keyboard(568)
    assert question.input_value() == 'Keep this unsent question'
    frame.locator('#close').tap()
    page.tap('#ai-chat-toggle')
    assert question.input_value() == 'Keep this unsent question'
    assert not errors, errors
    page.close()
    print('Mobile chat keyboard, API key, swipe dismissal and unsent draft passed')


def run(browser):
    check_chat_keyboard(browser)
    check_responsive_images(browser)
    check_rich_citation(browser)
    check_chart_layout(browser)
    page = offline_page(browser)
    errors = []
    page.on('pageerror', lambda exc: errors.append(str(exc)))
    page.route(ORIGIN + '/search/api/**', lambda route: route.fulfill(
        json={'hits': [{'title': 'Test search hit', 'slug': 'test-hit'}], 'totalHits': 1},
    ))
    page.route(ORIGIN + '/article', lambda route: route.fulfill(content_type='text/html', body=article(BODY)))
    page.route(ORIGIN + '/pages/first/**', lambda route: route.fulfill(content_type='text/html', body=article(BODY)))
    page.route(ORIGIN + '/short', lambda route: route.fulfill(content_type='text/html', body=article('<p>No headings</p>', chat=False)))
    for width in (320, 390, 768, 1024, 1280):
        page.set_viewport_size({'width': width, 'height': 844})
        page.goto(ORIGIN + '/article')
        logo = page.locator('.nav-logo')
        logo_width = 122 if width <= 860 else 171
        assert logo.evaluate('img => img.currentSrc').endswith(f'/logo-{logo_width}.webp')
        assert logo.evaluate('img => img.complete && img.naturalWidth > 0')
        details = page.locator('#post-toc details')
        assert details.evaluate('e => e.open') == (width > 860)
        assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
        buttons = page.locator('.article-actions button').all()
        assert len(buttons) == 3
        assert len({button.bounding_box()['y'] for button in buttons}) == 1
        assert all(button.bounding_box()['height'] >= 44 for button in buttons)
        assert page.locator('table').evaluate('e => e.scrollWidth > e.clientWidth')
        if width <= 768:
            assert page.locator('article img').evaluate('e => Math.abs(e.width / e.height - 2) < 0.03')
        if width <= 1040:
            controls = page.locator('.reading-tools button').all()
            boxes = [button.bounding_box() for button in controls]
            assert all(box and box['height'] >= 44 for box in boxes)
            assert all(a['x'] + a['width'] <= b['x'] for a, b in zip(boxes, boxes[1:]))
            page.click('#show-contents')
        assert details.evaluate('e => e.open')
        page.locator('#toc-list a').nth(1).press('Enter')
        assert page.url.endswith('#first-section--2')
        assert details.evaluate('e => e.open') == (width > 860)
        assert page.evaluate("""() => {
            const top = document.querySelector('#first-section--2').getBoundingClientRect().top;
            return top >= document.querySelector('#global-search-bar').offsetHeight && top < 160;
        }""")
        page.click('#scroll-to-bottom')
        assert page.evaluate('scrollY + innerHeight >= document.documentElement.scrollHeight - 1')
        page.click('#scroll-to-top')
        assert page.evaluate('scrollY === 0')
        if width <= 860:
            page.focus('#global-search-input')
            assert not page.locator('#ai-chat-toggle').is_visible()
            page.fill('#global-search-input', 'test')
            page.get_by_text('Test search hit', exact=True).wait_for()
            page.keyboard.press('Escape')
            page.locator('#global-search-input').blur()
            page.evaluate("window.dispatchEvent(new Event('beforeprint'))")
            assert details.evaluate('e => e.open')
            page.evaluate("window.dispatchEvent(new Event('afterprint'))")
            assert not details.evaluate('e => e.open')
        assert page.locator('#first-section-2').text_content() == 'First section 2'
        page.goto(ORIGIN + '/short')
        assert not page.locator('#ai-chat-toggle').count()
        assert not page.locator('#show-contents').is_visible()
        assert not page.locator('#post-toc').is_visible()
        for fragment in ('saved-link', 'first-section--2'):
            page.goto(ORIGIN + '/article#' + fragment)
            page.wait_for_function("""() => {
                const y = document.querySelector(location.hash).getBoundingClientRect().top;
                return y >= document.querySelector('#global-search-bar').offsetHeight && y < 160;
            }""")
        print(f'{width}px passed')
    page.set_viewport_size({'width': 320, 'height': 568})
    page.route('https://chat.test/', lambda route: route.fulfill(
        content_type='text/html',
        body="""<button onclick="parent.postMessage({type: 'vdw-chat-close'}, 'https://wiki.test')">Close</button>""",
    ))
    page.click('#ai-chat-toggle')
    assert page.locator('#ai-chat-panel').bounding_box()['height'] == 568
    page.frame_locator('#ai-chat-panel iframe').locator('button').click()
    page.locator('#ai-chat-toggle').wait_for()
    page.set_viewport_size({'width': 768, 'height': 844})
    check_article_actions(page)
    check_reader_events(page)
    assert not errors, errors


if __name__ == '__main__':
    with sync_playwright() as driver:
        run(driver.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE')))
