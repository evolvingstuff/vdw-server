"""Offline Playwright smoke test. Run with .venv/bin/python tests/editorial_review_ui.py."""

import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.editorial_review import render


def review(browser, folder, width):
    fixture = dict(article='Example article', url='https://vitamindwiki.com/pages/example/',
                   clicks=0, impressions=15, entrances=None, reason='A clearer preview.')
    packet = dict(items=[
        dict(fixture, id='one', kind='Title', original='Example article', proposed='New title'),
        dict(fixture, id='two', kind='Description', original='', proposed='A new description'),
        dict(fixture, id='three', kind='Link', original='', proposed='Further reading',
             placement='Below the heading', targetTitle='Related article',
             target='https://vitamindwiki.com/pages/related/'),
    ])
    path = folder / 'review.html'
    path.write_text(render(packet), encoding='utf-8')
    errors = []

    def open_page(storage=True):
        page = browser.new_page(viewport={'width': width, 'height': 800})
        page.set_default_timeout(3000)
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://**/*', lambda route: errors.append(route.request.url) or route.abort())
        if not storage:
            page.add_init_script("Object.defineProperty(window,'localStorage',{get(){throw Error()}})")
        page.goto(path.as_uri())
        return page

    page = open_page()
    assert page.locator('#metrics b').all_text_contents() == ['0', '15', '—']
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    page.fill('#draft', 'x' * 201)
    assert page.is_disabled('#approve')
    page.click('#restore')
    page.click('#approve')
    page.fill('#draft', 'My own title')
    assert page.inner_text('#status') == 'Pending · edited'
    note = 'Literal </script> & “quotes”'
    page.fill('#notes', note)
    page.click('#approve')
    page.click('#pending')
    page.click('#reject')
    page.reload()
    assert page.inner_text('#count') == '2 of 3 decided'
    assert page.inner_text('#target') == 'Related article ↗'
    if width <= 820:
        page.click('#browse')
    page.select_option('#filter', 'Approved')
    assert page.input_value('#draft') == 'My own title'
    assert page.input_value('#notes') == note
    page.fill('#draft', 'New edit')
    assert page.input_value('#filter') == ''
    page.click('#approve')
    with page.expect_download() as event:
        page.click('#download')
    result = folder / 'decisions.json'
    event.value.save_as(result)
    data = json.loads(result.read_text(encoding='utf-8'))
    assert data['suggestions'][0]['decision'] == dict(status='Approved', text='New edit', notes=note)
    page.close()

    page = open_page(storage=False)
    page.once('dialog', lambda dialog: dialog.accept())
    page.set_input_files('#file', result)
    page.get_by_text('2 of 3 decided').wait_for()
    page.click('#prev')
    assert page.inner_text('#status') == 'Rejected'
    page.click('#undo')
    assert 'Download before closing' in page.inner_text('#save')
    page.click('#prev')
    assert page.input_value('#draft') == 'New edit'
    assert page.input_value('#notes') == note
    data['version'] = 'stale'
    result.write_text(json.dumps(data))
    page.once('dialog', lambda dialog: dialog.accept())
    with page.expect_event('dialog') as prompt:
        page.set_input_files('#file', result)
    assert prompt.value.message.startswith('Could not load')
    assert page.inner_text('#count') == '1 of 3 decided'
    assert not errors, errors
    page.close()


if __name__ == '__main__':
    with TemporaryDirectory() as tmp, sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE'))
        for width in (375, 1280):
            review(browser, Path(tmp), width)
            print(f'Passed at {width}px')
        browser.close()
