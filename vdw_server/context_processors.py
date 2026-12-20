"""Custom template context processors for global UI components."""

from django.conf import settings


def search_preferences(_request):
    """Expose search-related configuration to templates."""
    return {
        'search_results_display_mode': settings.SEARCH_RESULTS_DISPLAY_MODE,
    }


def seo(request):
    """Canonical URL: always the primary domain, dropping query strings except pagination."""
    base_url = (settings.SITE_BASE_URL or '').rstrip('/')
    canonical_url = f"{base_url}{request.path}"
    # Only the all-pages directory paginates. Article and homepage query strings
    # (including ?page=) never select a different document.
    if request.resolver_match and request.resolver_match.url_name == 'page_list':
        number = request.GET.get('page', '').lstrip('0')
        if number.isascii() and number.isdigit() and number != '1':
            canonical_url += f"?page={number}"
    return {'canonical_url': canonical_url}
