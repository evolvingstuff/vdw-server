"""List the filters (and search) narrowing an admin change list, so the admin
can see at a glance why the list is shorter than expected."""

from django import template

from core.admin_filters import DateRangeFieldListFilter

register = template.Library()


def is_active(spec) -> bool:
    return any(value not in (None, '', []) for value in spec.used_parameters.values())


def describe(spec, changelist) -> str:
    if isinstance(spec, DateRangeFieldListFilter):
        choice = next(iter(spec.choices(changelist)))
        start, end = choice['from_value'], choice['to_value']
        if start and end:
            return f'{start} to {end}'
        return f'from {start}' if start else f'up to {end}'
    selected = [
        str(choice['display'])
        for choice in spec.choices(changelist)
        if choice.get('selected')
    ]
    return ', '.join(selected)


@register.simple_tag
def active_filters(changelist) -> list[dict]:
    active = []
    if changelist.query:
        active.append({
            'title': 'Search',
            'value': f'"{changelist.query}"',
            'remove_url': changelist.get_query_string(remove=['q', 'p']),
        })
    for spec in changelist.filter_specs:
        if not is_active(spec):
            continue
        active.append({
            'title': str(spec.title).capitalize(),
            'value': describe(spec, changelist),
            'remove_url': changelist.get_query_string(
                remove=[*spec.expected_parameters(), 'p']
            ),
        })
    return active


@register.filter
def filter_is_active(spec) -> bool:
    return is_active(spec)


@register.simple_tag
def clear_all_url(changelist) -> str:
    params = ['q', 'p']
    for spec in changelist.filter_specs:
        params.extend(spec.expected_parameters())
    return changelist.get_query_string(remove=params)
