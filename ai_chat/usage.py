"""Counting how much the AI features are used: the on-page chat and the MCP connector.

Only daily counts are kept (UsageCount). "People" counts need to know whether a visitor was
already counted today; for that the visitor's address is scrambled with a random value made
fresh each day, and both are deleted the next day. No cookies are involved.

The chat's events are also passed on to Plausible, next to the site's page views
(send_to_plausible). The connector's can't be: ChatGPT and Claude call it from their data
centers, and Plausible drops events that come from data-center addresses.

Counting never gets in the way: a failure is logged and the request carries on.
"""

from __future__ import annotations

import hashlib
import json
import logging
import secrets
import threading
import urllib.request

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from .models import UsageCount, UsageSalt, UsageVisitor

logger = logging.getLogger(__name__)

CHAT_PROVIDERS = ('anthropic', 'openai', 'gemini')
CONNECTOR_CLIENTS = ('chatgpt', 'claude', 'other')

_salt_cache: dict = {}


def _add_one(date, event: str) -> None:
    if UsageCount.objects.filter(date=date, event=event).update(count=F('count') + 1):
        return
    try:
        with transaction.atomic():
            UsageCount.objects.create(date=date, event=event, count=1)
    except IntegrityError:  # another request created the row just now
        UsageCount.objects.filter(date=date, event=event).update(count=F('count') + 1)


def count(event: str) -> None:
    """Add one to today's count of event."""
    try:
        _add_one(timezone.localdate(), event)
    except Exception:
        logger.exception('Could not count AI usage event %s', event)


def _salt(date) -> str:
    if date not in _salt_cache:
        _salt_cache.clear()
        record, _ = UsageSalt.objects.get_or_create(date=date, defaults={'salt': secrets.token_hex(32)})
        _salt_cache[date] = record.salt
    return _salt_cache[date]


def _address(request) -> str:
    # nginx passes the visitor's address in X-Real-IP; without nginx (local runs) it is REMOTE_ADDR.
    return request.META.get('HTTP_X_REAL_IP') or request.META.get('REMOTE_ADDR') or ''


def count_person(request, kind: str) -> None:
    """Add one to today's count of people for kind, unless this visitor was already counted today."""
    try:
        today = timezone.localdate()
        visitor = hashlib.sha256(f'{_salt(today)}:{_address(request)}'.encode()).hexdigest()[:32]
        try:
            with transaction.atomic():
                UsageVisitor.objects.create(date=today, kind=kind, visitor=visitor)
        except IntegrityError:
            return  # counted earlier today
        _add_one(today, kind)
        # Earlier days' scrambled addresses and salts are no longer needed.
        UsageVisitor.objects.filter(date__lt=today).delete()
        UsageSalt.objects.filter(date__lt=today).delete()
    except Exception:
        logger.exception('Could not count AI usage visitor for %s', kind)


def connector_client(request) -> str:
    """Which app is calling the connector, from how it names itself."""
    agent = request.headers.get('User-Agent', '').lower()
    if 'openai' in agent or 'chatgpt' in agent:
        return 'chatgpt'
    if 'claude' in agent or 'anthropic' in agent:
        return 'claude'
    return 'other'


PLAUSIBLE_EVENTS_URL = 'https://plausible.io/api/event'
PLAUSIBLE_TIMEOUT_SECONDS = 3


def _post_to_plausible(body: bytes, headers: dict) -> None:
    try:
        request = urllib.request.Request(PLAUSIBLE_EVENTS_URL, data=body, headers=headers, method='POST')
        with urllib.request.urlopen(request, timeout=PLAUSIBLE_TIMEOUT_SECONDS):
            pass
    except Exception as exc:
        logger.warning('Could not send AI usage event to Plausible: %s', exc)


def send_to_plausible(request, name: str, props: dict) -> None:
    """Record a chat event in Plausible as the visitor's own (their browser and address, as
    Plausible's page script sends them), without holding up the request."""
    domain = settings.PLAUSIBLE_EVENTS_DOMAIN
    agent = request.headers.get('User-Agent', '')
    if not domain or not agent:
        return
    body = json.dumps({
        'name': name,
        'domain': domain,
        # Not a real page: an address on the site, so the event joins the visitor's visit.
        'url': f"{settings.SITE_BASE_URL.rstrip('/')}/ai-chat",
        'props': props,
    }).encode()
    headers = {'User-Agent': agent, 'X-Forwarded-For': _address(request), 'Content-Type': 'application/json'}
    threading.Thread(target=_post_to_plausible, args=(body, headers), daemon=True).start()
