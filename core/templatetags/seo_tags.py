import json
from urllib.parse import urljoin

from django import template
from django.conf import settings
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from helper_functions.seo import meta_description_for

register = template.Library()


@register.filter
def meta_description(page) -> str:
    return meta_description_for(page)


@register.simple_tag
def social_preview_url():
    return urljoin(settings.SITE_BASE_URL, static('pages/images/social-preview.png'))


@register.simple_tag
def structured_data(page, canonical_url, description):
    """Describe the wiki page, without attributing its contents to the cited researchers."""
    if not canonical_url:
        return ''
    site_url = settings.SITE_BASE_URL.rstrip('/') + '/'
    website = {'@type': 'WebSite', 'name': 'VitaminDWiki', 'url': site_url}
    if getattr(page, 'page_type', None) == 'homepage':
        data = website
    else:
        data = {
            '@type': 'WebPage',
            'name': page.title,
            'url': canonical_url,
            'isPartOf': website,
            'dateModified': page.public_modified_date.isoformat(),
        }
        if getattr(page, 'status', None) == 'published':
            data.update({
                '@type': 'Article',
                'headline': page.title,
                'mainEntityOfPage': canonical_url,
                'datePublished': page.created_date.isoformat(),
            })
    if description:
        data['description'] = description
    # Escape HTML delimiters inside JSON, including a literal </script> in a title.
    payload = json.dumps({'@context': 'https://schema.org', **data}, ensure_ascii=False)
    payload = payload.translate({ord('<'): r'\u003C', ord('>'): r'\u003E', ord('&'): r'\u0026'})
    return format_html('<script type="application/ld+json">{}</script>', mark_safe(payload))
