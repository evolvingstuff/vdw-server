import os
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404, HttpResponse, HttpResponsePermanentRedirect, HttpResponseRedirect
from django.shortcuts import render
from django.utils.cache import get_conditional_response
from django.utils.http import http_date
from vdw_server.not_found_suggestions import get_not_found_requested_phrase, recovery_search_text, resolve_not_found


def page_detail_fallback(request, raw_slug):
    """Handle page-like URLs that failed the `<slug:slug>` route."""

    assert isinstance(raw_slug, str), f"raw_slug must be str, got {type(raw_slug)}"

    return custom_page_not_found(request, Http404(f"Page not found for raw slug {raw_slug!r}"))


def custom_page_not_found(request, exception, template_name="404.html"):
    """Render a friendly 404 page with the correct status code."""
    if settings.ENABLE_404_SUGGESTIONS:
        result = resolve_not_found(request)
        if result.redirect_url:
            # Exact address matches are permanent; fuzzy "very close" matches are temporary,
            # so a wrong guess is never cached by browsers or search engines.
            redirect_class = HttpResponsePermanentRedirect if result.permanent else HttpResponseRedirect
            return redirect_class(result.redirect_url)
        requested_phrase, suggestions = result.requested_phrase, result.suggestions
    else:
        requested_phrase = get_not_found_requested_phrase(request)
        suggestions = tuple()
    return render(
        request,
        template_name,
        {
            'requested_phrase': recovery_search_text(requested_phrase),
            'suggestions': suggestions,
        },
        status=404,
    )


def custom_server_error(request, template_name="500.html"):
    """Render a stable 500 page with a request ID for log correlation."""
    request_id = getattr(request, 'request_id', None)
    response = render(
        request,
        template_name,
        {
            'request_id': request_id,
        },
        status=500,
    )
    if request_id:
        response['X-Request-ID'] = request_id
    return response


def sitemap_xml(request):
    """Serve the most recently generated sitemap file."""
    sitemap_path = Path(getattr(settings, 'SITEMAP_FILE_PATH', settings.BASE_DIR / 'sitemap.xml'))

    try:
        sitemap = sitemap_path.open('rb')
    except FileNotFoundError as exc:
        raise Http404("Sitemap has not been generated yet.") from exc

    # Stat the open file so a concurrent atomic refresh cannot mix two generations.
    stat = os.fstat(sitemap.fileno())
    etag = f'"{stat.st_mtime_ns:x}-{stat.st_size:x}"'
    conditional = get_conditional_response(request, etag=etag, last_modified=int(stat.st_mtime))
    if conditional is not None:
        sitemap.close()
        response = conditional
    else:
        response = FileResponse(sitemap, content_type='application/xml')
    response['ETag'] = etag
    response['Last-Modified'] = http_date(stat.st_mtime)
    response['Content-Disposition'] = 'inline; filename="sitemap.xml"'
    return response


def google_site_verification(request, token):
    """Serve the google<token>.html verification file from the project root."""
    verification_dir = Path(getattr(settings, 'GOOGLE_VERIFICATION_DIR', settings.BASE_DIR))
    filename = f'google{token}.html'
    verification_path = verification_dir / filename

    if not verification_path.exists():
        raise Http404("Verification file not found.")

    response = FileResponse(verification_path.open('rb'), content_type='text/html')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


def robots_txt(request):
    """Allow crawling of content; keep crawlers out of admin, APIs and previews."""
    base_url = (settings.SITE_BASE_URL or '').rstrip('/')
    lines = [
        "User-agent: *",
        "Disallow: /admin/",
        "Disallow: /search/",
        "Disallow: /markdownx/",
        "Disallow: /pages/*/preview/",
        "",
        f"Sitemap: {base_url}/sitemap.xml",
        "",
    ]
    return HttpResponse("\n".join(lines), content_type="text/plain")
