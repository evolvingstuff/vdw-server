from datetime import timedelta

from django.contrib import admin
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from . import usage
from .models import ChatSettings, UsageCount, get_chat_settings


@admin.register(ChatSettings)
class ChatSettingsAdmin(admin.ModelAdmin):
    """One record: the list page goes straight to its edit form."""

    fields = ('enabled', 'strictness', 'extra_instructions')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        settings_record = get_chat_settings()
        return redirect(reverse('admin:ai_chat_chatsettings_change', args=[settings_record.pk]))


USAGE_DAYS = 30
USAGE_COLUMNS = [
    # (heading, events added together)
    ('People who opened the chat', ['chat.people_opened']),
    ('People who asked a question', ['chat.people_asked']),
    ('Questions: Claude', ['chat.question.anthropic']),
    ('Questions: OpenAI', ['chat.question.openai']),
    ('Questions: Gemini', ['chat.question.gemini']),
    ('Keys saved', [f'chat.setup.{provider}' for provider in usage.CHAT_PROVIDERS]),
    ('Chat wiki lookups', ['chat.lookup']),
    ('Connector sessions: ChatGPT', ['connector.connect.chatgpt']),
    ('Connector sessions: Claude', ['connector.connect.claude']),
    ('Connector sessions: other', ['connector.connect.other']),
    ('Connector wiki lookups', [f'connector.lookup.{client}' for client in usage.CONNECTOR_CLIENTS]),
]


@admin.register(UsageCount)
class UsageCountAdmin(admin.ModelAdmin):
    """Read-only: one table of daily counts for the chat and the connector."""

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        today = timezone.localdate()
        days = [today - timedelta(days=offset) for offset in range(USAGE_DAYS)]
        counts = {
            (row.date, row.event): row.count
            for row in UsageCount.objects.filter(date__gte=days[-1])
        }
        rows = [
            {'date': day, 'values': [sum(counts.get((day, event), 0) for event in events) for _, events in USAGE_COLUMNS]}
            for day in days
        ]
        context = {
            **self.admin_site.each_context(request),
            'title': 'AI usage',
            'opts': self.model._meta,
            'headings': [heading for heading, _ in USAGE_COLUMNS],
            'rows': rows,
            'totals': [sum(row['values'][index] for row in rows) for index in range(len(USAGE_COLUMNS))],
            'days': USAGE_DAYS,
        }
        return render(request, 'admin/ai_chat/usage.html', context)
