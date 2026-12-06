"""Bring pages up to date after a topic (Tag) is created, renamed or deleted.

Without this, such a change only reached search (and the title-implied topic links) at the
next full reindex, which editors can't run. The work runs in a background thread after the
admin save commits, so the admin stays fast; it touches only the affected pages:
- pages linked to the topic (assigned, or implied by their title), whose search documents
  carry the topic's name and whose rank can depend on it;
- for a new or re-slugged topic, pages whose title now implies it.
"""

from __future__ import annotations

import logging
import threading
from typing import Callable, Iterable, List, Set

from django.conf import settings
from django.db import close_old_connections

from pages.models import Page, _HAND_ASSIGNED_ONLY_TAG_SLUG, _title_slug_haystack
from search.search import format_page_for_search, get_search_client

logger = logging.getLogger(__name__)

BATCH_SIZE = 100


def run_in_background(work: Callable[[], None]) -> None:
    """Separate so tests can run the work inline."""
    threading.Thread(target=work, name='tag-page-refresh', daemon=True).start()


def pages_implied_by_slug(slug: str) -> Set[int]:
    """Published pages whose title implies the tag (same rule as Page.update_derived_tags)."""
    if not slug or _HAND_ASSIGNED_ONLY_TAG_SLUG.search(slug):
        return set()
    needle = f"-{slug}-"
    titles = Page.objects.filter(status='published').order_by().values_list('id', 'title')
    return {pid for pid, title in titles.iterator(chunk_size=2000) if needle in _title_slug_haystack(title)}


def refresh_pages(page_ids: Iterable[int]) -> int:
    """Recompute derived tags and re-index the given published pages. Returns how many."""
    ids: List[int] = sorted(set(page_ids))
    index = get_search_client().index(settings.MEILISEARCH_INDEX_NAME) if ids else None
    done = 0
    for start in range(0, len(ids), BATCH_SIZE):
        chunk = ids[start:start + BATCH_SIZE]
        documents = []
        for page in Page.objects.filter(pk__in=chunk, status='published').prefetch_related('derived_tags'):
            if page.update_derived_tags():
                page = Page.objects.prefetch_related('derived_tags').get(pk=page.pk)
            documents.append(format_page_for_search(page))
        if documents:
            index.add_documents(documents)
        done += len(documents)
    return done


def refresh_in_background(page_ids: Iterable[int], implied_slug: str | None, reason: str) -> None:
    page_ids = set(page_ids)

    def work():
        close_old_connections()
        try:
            ids = page_ids | (pages_implied_by_slug(implied_slug) if implied_slug else set())
            count = refresh_pages(ids)
            logger.info("Topic change (%s): refreshed %d pages", reason, count)
        except Exception:
            logger.exception("Topic change (%s): refreshing pages failed", reason)
        finally:
            close_old_connections()

    run_in_background(work)
