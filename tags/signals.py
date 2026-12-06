from django.db import transaction
from django.db.models.signals import m2m_changed, post_delete, post_save, pre_delete, pre_save
from django.dispatch import receiver

from pages.models import Page

from . import page_refresh
from .models import Tag
from .services import mark_topics_changed


@receiver(post_save, sender=Page)
@receiver(post_delete, sender=Page)
@receiver(post_save, sender=Tag)
@receiver(post_delete, sender=Tag)
def topics_changed_on_save(sender, **kwargs):
    mark_topics_changed()


@receiver(m2m_changed, sender=Page.tags.through)
@receiver(m2m_changed, sender=Page.derived_tags.through)
def topics_changed_on_tagging(sender, action, **kwargs):
    if action in ('post_add', 'post_remove', 'post_clear'):
        mark_topics_changed()


# --- Keep pages current when a topic is created, renamed or deleted (see page_refresh.py) ---

def _linked_page_ids(tag: Tag) -> set:
    return set(Page.derived_tags.through.objects.filter(tag_id=tag.pk).values_list('page_id', flat=True))


@receiver(pre_save, sender=Tag)
def remember_tag_before_save(sender, instance, **kwargs):
    old = Tag.objects.filter(pk=instance.pk).values('name', 'slug').first() if instance.pk else None
    instance._before_save = old


@receiver(post_save, sender=Tag)
def refresh_pages_after_tag_save(sender, instance, created, **kwargs):
    old = getattr(instance, '_before_save', None)
    name_changed = old is not None and old['name'] != instance.name
    slug_changed = old is not None and old['slug'] != instance.slug
    if not (created or name_changed or slug_changed):
        return
    linked = set() if created else _linked_page_ids(instance)
    implied_slug = instance.slug if (created or slug_changed) else None
    reason = f"tag {instance.slug!r} {'created' if created else 'changed'}"
    transaction.on_commit(lambda: page_refresh.refresh_in_background(linked, implied_slug, reason))


@receiver(pre_delete, sender=Tag)
def remember_pages_before_tag_delete(sender, instance, **kwargs):
    instance._linked_before_delete = _linked_page_ids(instance)


@receiver(post_delete, sender=Tag)
def refresh_pages_after_tag_delete(sender, instance, **kwargs):
    linked = getattr(instance, '_linked_before_delete', set())
    if linked:
        reason = f"tag {instance.slug!r} deleted"
        transaction.on_commit(lambda: page_refresh.refresh_in_background(linked, None, reason))
