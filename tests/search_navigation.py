"""Offline search navigation checks. Run with .venv/bin/python tests/search_navigation.py."""
import os
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

from mobile_reading import ORIGIN, article, offline_page


def run(browser, width):
    page = offline_page(browser)
    page.set_viewport_size({'width': width, 'height': 760})
    errors = []
    page.on('pageerror', lambda e: errors.append(str(e)))
    page.route(ORIGIN + '/start', lambda r: r.fulfill(content_type='text/html', body=article('Article')))
    page.route(ORIGIN + '/search/?**', lambda r: r.fulfill(content_type='text/html', body='Full results'))
    page.route(ORIGIN + '/pages/hit-*/', lambda r: r.fulfill(content_type='text/html', body='Article'))
    # Hold individual responses, including after cancellation, to test races deterministically.
    page.add_init_script("""window.requests = [];
        window.fetch = url => new Promise(resolve => requests.push({url, resolve}));
        window.reply = (index, ok=true) => requests[index].resolve({
            ok, json: () => Promise.resolve({totalHits:50, hits:Array.from({length:50}, (_, i) =>
                ({title:'<em>Sleep</em> <span>article</span> '+i,slug:'hit-'+i}))})
        });""")
    page.goto(ORIGIN + '/start')
    field = page.get_by_role('combobox', name='Search VitaminDWiki')
    popup = page.locator('#search-dropdown')
    for index, key in enumerate(['clear', 'Escape', 'Tab']):
        field.fill('sleep')
        page.wait_for_function(f'requests.length === {index+1}')
        if key == 'clear':
            field.fill('')
        else:
            field.press(key)
        page.evaluate(f'reply({index})')
        assert not popup.is_visible()
        assert field.get_attribute('aria-expanded') == 'false'
    field.fill('broken')
    page.wait_for_function('requests.length === 4')
    page.evaluate('reply(3, false)')
    page.get_by_text('Search unavailable. Please try again.').wait_for()
    field.fill('sleep')
    page.wait_for_function('requests.length === 5')
    page.evaluate('reply(4)')
    page.get_by_role('option').first.wait_for()
    assert page.locator('.result-title em').count() == 50
    assert page.locator('.result-title span').count() == 0
    for _ in range(25):
        field.press('ArrowDown')
    for _ in range(22):
        field.press('ArrowUp')
    assert field.get_attribute('aria-activedescendant') == 'global-hit-2'
    assert page.evaluate("""() => {
        const item = document.querySelector('[aria-selected=true]').getBoundingClientRect();
        const popup = document.getElementById('search-dropdown').getBoundingClientRect();
        return item.bottom <= popup.bottom + 1 &&
               item.top >= document.getElementById('search-results-count').getBoundingClientRect().bottom - 1;
    }""")
    field.press('Enter')
    page.wait_for_url(ORIGIN + '/pages/hit-2/')
    page.goto(ORIGIN + '/start')
    field.fill('  D3 & K2  ')
    field.press('Enter')
    page.wait_for_url(ORIGIN + '/search/?**')
    assert parse_qs(urlsplit(page.url).query) == {'q': ['D3 & K2']}
    assert not errors, errors
    page.close()
    print(width, 'passed')


if __name__ == '__main__':
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE'))
        for width in [390, 1280]:
            run(browser, width)
