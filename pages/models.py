import re

from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from core.models import ContentBase
from tags.models import Tag


# Summary, Overview and Details tags are assigned by hand: the word in a title doesn't make a
# page one ("details behind paywall"). (Study-type tags such as Meta-analysis, RCT and Many
# studies are still implied by the title.)
_HAND_ASSIGNED_ONLY_TAG_SLUG = re.compile(r'(?:^|-)(?:summary|overview|details)(?:-|$)')


def _title_slug_haystack(title: str) -> str:
    assert isinstance(title, str), f"title must be str, got {type(title)}"
    title_slug = slugify(title)
    if not title_slug:
        return ''
    return f"-{title_slug}-"


class Page(ContentBase):
    STATUS_CHOICES = [
        ('draft', 'Draft'),
        ('published', 'Published'),
    ]

    # Core fields
    title = models.CharField(max_length=200)
    slug = models.SlugField(unique=True, blank=True, max_length=200)
    
    # Metadata
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='draft')
    created_date = models.DateTimeField(default=timezone.now)
    modified_date = models.DateTimeField(auto_now=True)
    public_modified_date = models.DateTimeField(default=timezone.now, editable=False)
    
    # Tag system with ontology support
    tags = models.ManyToManyField(Tag, related_name='pages', blank=True)
    derived_tags = models.ManyToManyField(Tag, related_name='derived_pages', blank=True, editable=False)
    
    # SEO/Display
    meta_description = models.TextField(blank=True)
    
    # Internal notes (not displayed on frontend)
    notes = models.TextField(blank=True, help_text="Internal notes about this page (not displayed publicly)")
    
    # Migration fields (not editable in admin)
    original_page_id = models.IntegerField(null=True, blank=True, editable=False)
    aliases = models.TextField(blank=True, editable=False, help_text="Old URLs for redirects, one per line")
    front_matter = models.TextField(blank=True, null=True, editable=False, help_text="Original frontmatter JSON for debugging")
    original_tiki = models.TextField(blank=True, null=True, editable=False, help_text="Original Tiki wiki markup for reference")
    redacted_count = models.IntegerField(default=0, help_text="Number of censored sections from Tiki conversion")
    
    def save(self, *args, update_public_modified_date=True, **kwargs):
        assert isinstance(update_public_modified_date, bool), (
            "update_public_modified_date must be a bool"
        )

        # Auto-generate slug if not provided
        if not self.slug:
            self.slug = slugify(self.title)
            # Ensure uniqueness
            original_slug = self.slug
            counter = 1
            while Page.objects.filter(slug=self.slug).exclude(pk=self.pk).exists():
                self.slug = f"{original_slug}-{counter}"
                counter += 1

        if update_public_modified_date:
            self.public_modified_date = timezone.now()

        # Call parent save (ContentBase) which handles markdown processing
        super().save(*args, **kwargs)

        # Sync derived_tags (explicit tags + implied tags from title)
        if self.pk:  # Only if the page has been saved
            self.update_derived_tags()

    def update_derived_tags(self) -> bool:
        """Set derived_tags to the explicit tags plus title-implied ones. Writes only when they
        changed (a full reindex touches every page while the live site uses the database), and
        returns whether they did."""
        assert self.pk, "Page must be saved before updating derived tags"

        explicit_tags = list(self.tags.all())
        explicit_ids = {tag.pk for tag in explicit_tags}
        title_haystack = _title_slug_haystack(self.title)

        implied_tags = []
        for tag in (Tag.objects.only('id', 'slug') if title_haystack else []):
            if tag.pk in explicit_ids:
                continue
            if not tag.slug or _HAND_ASSIGNED_ONLY_TAG_SLUG.search(tag.slug):
                continue
            if f"-{tag.slug}-" in title_haystack:
                implied_tags.append(tag)

        new_tags = [*explicit_tags, *implied_tags]
        current_ids = set(self.derived_tags.values_list('id', flat=True))
        if current_ids == {tag.pk for tag in new_tags}:
            return False
        self.derived_tags.set(new_tags)
        return True
    
    def __str__(self):
        return self.title
    
    class Meta:
        ordering = ['-created_date']
        db_table = 'posts_post'
        verbose_name = 'Page'
        verbose_name_plural = 'Pages'
        indexes = [
            # Covering index for "Most Recent" and the topic index build: lets SQLite read
            # these small columns from the index instead of scanning the ~1 GB table
            # (rows hold the full page text).
            models.Index(
                fields=['status', 'public_modified_date', 'created_date', 'id', 'title', 'slug'],
                name='page_status_recent_cover',
            ),
        ]


class PageContentBackup(models.Model):
    """Original markdown saved before a bulk automated rewrite, so it can be restored."""

    page_id = models.IntegerField(db_index=True)
    content_md = models.TextField()
    reason = models.CharField(max_length=100)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = 'posts_page_content_backup'

    def __str__(self):
        return f"Backup of page {self.page_id} ({self.reason})"
