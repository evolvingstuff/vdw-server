"""Offline keyboard checks. Run with .venv/bin/python tests/accessibility.py."""
import os

from django.core.paginator import Paginator
from django.template.loader import render_to_string
from playwright.sync_api import expect, sync_playwright

from mobile_reading import BODY, ORIGIN, article, offline_page


def check_article(page):
    html = article(BODY.replace('Second heading', '<a href="#saved-link">Next link</a>'))
    page.route(ORIGIN + '/article', lambda route: route.fulfill(content_type='text/html', body=html))
    page.goto(ORIGIN + '/article')
    press = page.keyboard.press
    press('Tab')
    skip = page.get_by_role('link', name='Skip to main content')
    expect(skip).to_be_focused()
    expect(skip).to_be_in_viewport()
    expect(skip).to_have_css('outline-style', 'solid')
    press('Enter')
    expect(page.get_by_role('main')).to_be_focused()
    press('Tab')
    expect(page.locator('[data-share]')).to_be_focused()

    field = page.get_by_role('combobox')
    page.route(ORIGIN + '/search/api/**', lambda route: route.fulfill(
        json={'hits': [{'title': 'Test result', 'slug': 'test'}], 'totalHits': 1},
    ))
    field.fill('test')
    expect(page.get_by_role('option')).to_be_visible()
    field.press('Shift+Tab')
    expect(page.locator('.nav-left a').last).to_be_focused()
    press('Tab')
    expect(field).to_be_focused()
    press('Tab')
    expect(page.get_by_role('link', name='How search works')).to_be_focused()
    press('Tab')
    expect(page.locator('.nav-right a')).to_be_focused()
    for item in page.locator('.nav-left a, .nav-right a, #global-search-input').all():
        assert item.bounding_box()['height'] >= 44

    summary = page.locator('#post-toc summary')
    if page.locator('#show-contents').is_visible():
        page.locator('#show-contents').press('Enter')
        expect(summary).to_be_focused()
    summary.press('Tab')
    expect(page.get_by_role('link', name='Skip to article text')).to_be_focused()
    press('Enter')
    expect(page.locator('#vdw-article-body')).to_be_focused()
    page.locator('#toc-list a').nth(1).press('Enter')
    target = page.locator('#first-section--2')
    expect(target).to_be_focused()
    assert target.bounding_box()['y'] >= page.locator('#global-search-bar').bounding_box()['height']
    press('Tab')
    expect(page.get_by_role('link', name='Next link')).to_be_focused()
    page.locator('#scroll-to-bottom').press('Enter')
    expect(page.locator('.visited-links-note')).to_be_focused()
    page.locator('#scroll-to-top').press('Space')
    expect(page.get_by_role('main')).to_be_focused()


def check_topics(page):
    html = render_to_string('tags/tag_list.html', {
        'topics': [
            {'slug': 'bone', 'name': 'Bone', 'count': 4300},
            {'slug': 'magnesium', 'name': 'Magnesium', 'count': 3000},
            {'slug': 'zinc', 'name': 'Zinc', 'count': 10},
        ], 'list_limit': 5000, 'initial_rows': 2,
    })
    page.route(ORIGIN + '/tags/', lambda route: route.fulfill(content_type='text/html', body=html))
    page.goto(ORIGIN + '/tags/')
    # Resolve each count request only after the keyboard has moved.
    page.evaluate("""() => {
        window.pending = [];
        window.fetch = () => new Promise(resolve => pending.push(resolve));
        window.reply = () => pending.shift()({
            ok: true, json: async () => ({counts: {bone: 4, magnesium: 3}, total: 4})
        });
    }""")
    sort = page.get_by_role('button', name='A–Z')
    sort.press('Enter')
    expect(sort).to_have_attribute('aria-pressed', 'true')
    page.locator('#show-all-topics').press('Enter')
    expect(page.get_by_role('checkbox', name='Select Zinc')).to_be_focused()
    bone = page.get_by_role('checkbox', name='Select Bone')
    bone.press('Space')
    expect(bone).to_be_checked()
    expect(bone).to_be_focused()
    assert bone.evaluate("""el => {
        const box = el.getBoundingClientRect();
        return document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2) === el;
    }"""), 'Selected topic is obscured'
    page.keyboard.press('Tab')
    view = page.get_by_role('link', name='View Pages about Bone')
    expect(view).to_be_focused()
    page.evaluate('reply()')
    expect(page.locator('#count-header')).to_have_text('Pages shared')
    expect(view).to_be_focused()
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
    bone.press('Space')
    bone.press('Space')
    page.get_by_role('button', name='Remove Bone').press('Enter')
    expect(sort).to_be_focused()
    page.evaluate('reply()')
    expect(page.locator('#count-header')).to_have_text('Pages')
    expect(page.get_by_role('checkbox', name='Select Zinc')).to_be_enabled()


def check_pagination(page):
    pages = Paginator([{'slug': 'example', 'title': 'Example'}] * 744, 1).page(351)
    html = render_to_string('pages/page_list.html', {'pages': pages})
    page.route(ORIGIN + '/all', lambda route: route.fulfill(content_type='text/html', body=html))
    page.goto(ORIGIN + '/all')
    nav = page.get_by_role('navigation', name='Article pages')
    expect(nav.locator('[aria-current="page"]')).to_have_text('351')
    for name in ('First', 'Previous', 'Next', 'Last'):
        box = nav.get_by_role('link', name=name + ' page').bounding_box()
        assert box['width'] >= 44 and box['height'] >= 44, box
    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')


if __name__ == '__main__':
    with sync_playwright() as driver:
        browser = driver.chromium.launch(executable_path=os.getenv('CHROMIUM_EXECUTABLE'))
        for width in (320, 768, 1280):
            page = offline_page(browser)
            errors = []
            page.on('pageerror', lambda error: errors.append(str(error)))
            page.set_viewport_size({'width': width, 'height': 800})
            check_article(page)
            check_topics(page)
            check_pagination(page)
            assert not errors, errors
            page.close()
            print(f'Keyboard navigation, topics and pagination passed at {width}px')
        browser.close()
