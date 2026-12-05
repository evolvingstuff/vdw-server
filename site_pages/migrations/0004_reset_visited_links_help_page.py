"""Create the "How to reset visited links" help page (/reset-visited-links/).

Linked from the note under every page. Seeded once; after that it is an ordinary site
page, edited in the admin. Nothing happens if a page with the slug exists.
"""

from django.db import migrations
from django.utils import timezone

SLUG = 'reset-visited-links'
TITLE = 'How to reset visited links'
META_DESCRIPTION = (
    'Links you have opened on VitaminDWiki turn purple. How to reset them on a phone or computer.'
)

CONTENT_MD = """On VitaminDWiki, a link you have already opened is shown in **purple** instead of blue. This helps you see which pages you have already read.

Your browser decides this from its own history. VitaminDWiki does not store it, so:

- It only shows links you opened in **this browser, on this device**.
- To make links blue again, you clear your browser's history. VitaminDWiki cannot do it for you.

The menu names below change from time to time, so they may differ slightly on your device.

---

### iPhone or iPad (Safari)

1. Open the **Settings** app.
2. Tap **Apps**, then **Safari**. (On older iPhones, Safari is directly in Settings.)
3. Tap **Clear History and Website Data**, choose how far back, and confirm.

This clears history for all websites, and may sign you out of some.

### iPhone or iPad (Chrome)

1. Tap the **⋯** button at the bottom right.
2. Tap **Delete Browsing Data**.
3. Choose a time range, tick only **Browsing History**, and tap **Delete**.

### Android phone (Chrome)

1. Tap the **⋮** button at the top right.
2. Tap **Delete browsing data** (on some phones: **History**, then **Delete browsing data**).
3. Choose a time range, tick only **Browsing history**, and tap **Delete data**.

---

### Computer: reset only VitaminDWiki

**Chrome or Edge**

1. Press **Ctrl+H** (Windows) or **Cmd+Y** (Mac) to open your history.
2. Search for **vitamindwiki**.
3. Tick the pages you want to reset, then click **Delete**.

**Firefox**

1. Press **Ctrl+Shift+H** (Windows) or **Cmd+Shift+H** (Mac) to open your history.
2. Search for **vitamindwiki**.
3. Right-click one of the pages and choose **Forget About This Site**.

### Computer: reset everything

In Chrome, Edge or Firefox, press **Ctrl+Shift+Delete** (Windows) or **Cmd+Shift+Delete** (Mac), choose a time range, tick only browsing history, and confirm.

In Safari on a Mac, open the **History** menu and choose **Clear History**.
"""


def create_page(apps, schema_editor):
    from core.models import derive_content_fields

    SitePage = apps.get_model('pages', 'SitePage')
    if SitePage.objects.filter(slug=SLUG).exists():
        return
    content_html, content_text, character_count = derive_content_fields(CONTENT_MD)
    SitePage.objects.create(
        title=TITLE,
        slug=SLUG,
        page_type='custom',
        is_published=True,
        meta_description=META_DESCRIPTION,
        content_md=CONTENT_MD,
        content_html=content_html,
        content_text=content_text,
        character_count=character_count,
        public_modified_date=timezone.now(),
    )


def remove_page(apps, schema_editor):
    apps.get_model('pages', 'SitePage').objects.filter(slug=SLUG, title=TITLE).delete()


class Migration(migrations.Migration):
    dependencies = [
        ('pages', '0003_ai_connector_help_page'),
    ]

    operations = [
        migrations.RunPython(create_page, remove_page),
    ]
