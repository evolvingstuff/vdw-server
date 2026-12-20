"""
URL configuration for vdw_server project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import include, path, re_path
from django.conf import settings
from django.conf.urls.static import static
from django.views.generic import RedirectView
from pages.views import preview_markdown, page_list, recent_page_list, page_detail, page_preview, upload_media
from site_pages.views import homepage, site_page_detail
from search.views import search_api, search_page
from vdw_server.admin_views import code_search, manual_backup, manual_restore, refresh_sitemap
from vdw_server.llms_txt import llms_txt
from wiki_api.mcp import mcp_endpoint
from vdw_server.views import google_site_verification, page_detail_fallback, robots_txt, sitemap_xml

handler404 = 'vdw_server.views.custom_page_not_found'
handler500 = 'vdw_server.views.custom_server_error'

urlpatterns = [
    path('admin/preview-markdown/', preview_markdown, name='preview_markdown'),
    path('admin/upload-media/', upload_media, name='upload_media'),
    path('admin/code-search/', admin.site.admin_view(code_search), name='admin_code_search'),
    path('admin/manual-backup/', admin.site.admin_view(manual_backup), name='manual_backup'),
    path('admin/manual-restore/', admin.site.admin_view(manual_restore), name='manual_restore'),
    path('admin/refresh-sitemap/', admin.site.admin_view(refresh_sitemap), name='refresh_sitemap'),
    path('admin/', admin.site.urls),
    path('search/api/', search_api, name='search_api'),  # Keep API for global search
    path('search/', search_page, name='search_page'),  # Full results page (old Tiki search links)
    path('sitemap.xml', sitemap_xml, name='sitemap_xml'),
    path('robots.txt', robots_txt, name='robots_txt'),
    path('llms.txt', llms_txt, name='llms_txt'),
    path('api/', include('wiki_api.urls')),  # read-only JSON for AI assistants
    path('mcp', mcp_endpoint, name='mcp'),  # connector for people's own ChatGPT/Claude apps
    path('mcp/', mcp_endpoint),
    re_path(r'^google(?P<token>[A-Za-z0-9]+)\.html$', google_site_verification, name='google_site_verification'),
    path('pages/', page_list, name='page_list'),
    path('pages/recent/', recent_page_list, name='recent_page_list'),
    path('pages/recent', RedirectView.as_view(pattern_name='recent_page_list', permanent=True, query_string=True)),
    path('pages/<slug:slug>/preview/', page_preview, name='page_preview'),
    path('pages/<slug:slug>/', page_detail, name='page_detail'),
    path('pages/<slug:slug>', page_detail),
    path('pages/<path:raw_slug>/', page_detail_fallback, name='page_detail_fallback'),
    # Legacy URLs for backwards compatibility
    path('posts/', RedirectView.as_view(pattern_name='page_list', permanent=True)),
    path('posts/<slug:slug>/', RedirectView.as_view(pattern_name='page_detail', permanent=True)),
    path('VitaminDWiki', RedirectView.as_view(pattern_name='homepage', permanent=True)),
    path('VitaminDWiki/', RedirectView.as_view(pattern_name='homepage', permanent=True)),
    path('tags/', include('tags.urls')),  # Tags filtering
    path('markdownx/', include('markdownx.urls')),

    # Page routes (must come last to avoid catching other URLs)
    path('', homepage, name='homepage'),  # Homepage
    path('<slug:slug>/', site_page_detail, name='site_page_detail'),  # Other site pages
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
