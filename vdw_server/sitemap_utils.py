"""Helpers for building and persisting the static sitemap."""

from __future__ import annotations

from datetime import timezone as datetime_timezone
import tempfile
from pathlib import Path
from typing import List, Sequence, Tuple
from xml.etree.ElementTree import Element, SubElement, tostring

from django.conf import settings
from django.urls import reverse
from django.utils import timezone

from pages.models import Page
from site_pages.models import SitePage
from tags.models import Tag


UrlEntry = Tuple[str, str | None]


def refresh_sitemap(base_url: str) -> Path:
    """Regenerate the sitemap XML and atomically write it to disk."""
    normalized_base = _normalize_base_url(base_url)
    entries = _collect_entries(normalized_base)
    xml_payload = _render_xml(entries)
    return _write_to_disk(xml_payload)


def _normalize_base_url(base_url: str) -> str:
    normalized = base_url.strip()
    if not normalized:
        raise ValueError("base_url cannot be empty")
    # Drop trailing slash so pathname concatenation is consistent.
    while normalized.endswith('/'):
        normalized = normalized[:-1]
    if '://' not in normalized:
        raise ValueError(f"base_url must include protocol (got {normalized!r})")
    return normalized


def _collect_entries(base_url: str) -> List[UrlEntry]:
    # These navigable directories have no reliable single modification date.
    entries = [
        (_absolute_url(base_url, reverse(view)), None)
        for view in ('tag_list', 'page_list', 'recent_page_list')
    ]

    site_pages = SitePage.objects.filter(is_published=True).only('slug', 'page_type', 'public_modified_date')
    for site_page in site_pages:
        path = site_page.get_absolute_url()
        entries.append((
            _absolute_url(base_url, path),
            _format_lastmod(site_page.public_modified_date),
        ))

    # Only slug/date/id are read, all from the page_status_recent_cover index: loading whole
    # Page rows (with full article text) meant reading the ~1 GB database and made the
    # admin "Refresh Sitemap" request time out on the server.
    published = list(
        Page.objects.filter(status='published').order_by().values_list('id', 'slug', 'public_modified_date')
    )
    page_url = reverse('page_detail', args=['SLUG'])
    modified_by_id = {}
    for page_id, slug, modified in published:
        if not slug or slug == 'recent':  # reserved for the directory above
            continue
        modified_by_id[page_id] = modified
        entries.append((
            _absolute_url(base_url, page_url.replace('SLUG', slug)),
            _format_lastmod(modified),
        ))

    # Tag pages are topic hubs; lastmod is the newest update among their published pages.
    tag_last_update = {}
    for page_id, tag_id in Page.derived_tags.through.objects.values_list('page_id', 'tag_id'):
        modified = modified_by_id.get(page_id)
        if modified is not None and (tag_id not in tag_last_update or modified > tag_last_update[tag_id]):
            tag_last_update[tag_id] = modified
    tag_url = reverse('tag_pages', args=['SLUG'])
    # Keep the editorial review list available to editors without advertising it here.
    topics = Tag.objects.filter(id__in=tag_last_update).exclude(slug__in=['', 'z-delete-page'])
    for tag_id, slug in topics.values_list('id', 'slug'):
        entries.append((
            _absolute_url(base_url, tag_url.replace('SLUG', slug)),
            _format_lastmod(tag_last_update[tag_id]),
        ))

    # Keep output deterministic regardless of query ordering.
    entries.sort(key=lambda entry: entry[0])
    return entries


def _absolute_url(base_url: str, path: str) -> str:
    if not path.startswith('/'):
        raise ValueError(f"Sitemap paths must start with '/': {path!r}")
    return f"{base_url}{path}"


def _format_lastmod(value) -> str | None:
    if value is None:
        return None
    aware = value
    if timezone.is_naive(aware):
        aware = timezone.make_aware(aware, datetime_timezone.utc)
    aware = aware.astimezone(datetime_timezone.utc)
    return aware.isoformat(timespec='seconds')


def _render_xml(entries: Sequence[UrlEntry]) -> str:
    urlset = Element('urlset', {
        'xmlns': 'http://www.sitemaps.org/schemas/sitemap/0.9',
    })
    for loc, lastmod in entries:
        url_el = SubElement(urlset, 'url')
        loc_el = SubElement(url_el, 'loc')
        loc_el.text = loc
        if lastmod:
            lastmod_el = SubElement(url_el, 'lastmod')
            lastmod_el.text = lastmod

    xml_bytes = tostring(urlset, encoding='utf-8', xml_declaration=True)
    return xml_bytes.decode('utf-8')


def _write_to_disk(xml_payload: str) -> Path:
    sitemap_path = Path(getattr(settings, 'SITEMAP_FILE_PATH', settings.BASE_DIR / 'sitemap.xml'))
    sitemap_path.parent.mkdir(parents=True, exist_ok=True)

    with tempfile.NamedTemporaryFile('w', encoding='utf-8', delete=False, dir=str(sitemap_path.parent)) as handle:
        handle.write(xml_payload)
        tmp_name = handle.name

    tmp_path = Path(tmp_name)
    tmp_path.replace(sitemap_path)
    return sitemap_path
