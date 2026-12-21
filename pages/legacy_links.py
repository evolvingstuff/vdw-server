"""Reviewed destinations for old wiki links. Do not infer permanent redirects by similarity."""

import re

from django.urls import reverse

from .models import Page

# Old Tiki directory links were imported as article slugs. All Pages is ordered
# by creation date, unlike Most Recent which also includes edits.
DIRECTORIES = {
    'tiki-indexphp': 'homepage',
    'tiki-listpagesphp': 'page_list',
    'new-pages': 'page_list',
    'vdwnews': 'page_list',
}

# Renamed overviews and an imported blog post. File and blog ID placeholders
# such as tiki-download-filephp have many unrelated targets and must stay out.
RENAMES = {
    'restless-legs-syndrome-dramatically-reduced-by-vitamin-d-etc':
        'restless-legs-syndrome-vitamin-d-iron-etc-many-studies',
    'overview-sickle-cell-and-vitamin-d': 'sickle-cell-treated-by-vitamin-d-many-studies',
    'yeast-infection-and-vitamin-d-many-studies': 'yeast-infection-candida-etc-and-vitamin-d-many-studies',
    'long-covid-is-now-the-biggest-covid-concern-many-studies': 'long-covid-many-studies',
    'blogpost102-spray-vitamin-d-inside-cheek-in-case-of-emergency':
        'spray-vitamin-d-inside-cheek-in-case-of-emergency',
}

# Several links to the old list page specified a title search. Recover the term
# only from these known labels, including the two identical Holick references.
_SEARCH_LABELS = {
    'Search for COPD in title': 'COPD',
    'PRETERM in 69 titles in VitaminDWiki as of Dec 2019': 'PRETERM',
    'Search VitaminDWik for BACTERIA in title': 'BACTERIA',
    'Web pages with RCT in the title': 'RCT',
    'List of web pages with RCT in the title': 'RCT',
    '43 pages have the word MONTHLY in the title': 'MONTHLY',
}
_OLD_SLUGS = DIRECTORIES.keys() | RENAMES.keys()
_OLD_HREF = re.compile(
    r'(?P<prefix><a\b[^>]*?\shref=["\'])/pages/(?P<slug>' +
    '|'.join(map(re.escape, sorted(_OLD_SLUGS))) + r')/?(?=["\'?#])', re.I
)


def destinations(slugs):
    """Check all links in one query, respecting newly used addresses and unpublished targets."""
    old = _OLD_SLUGS.intersection(slugs)
    if not old:
        return {}
    candidates = old | {RENAMES[s] for s in old if s in RENAMES}
    statuses = dict(Page.objects.filter(slug__in=candidates).order_by().values_list('slug', 'status'))
    urls = {}
    for slug in old - statuses.keys():
        if slug in DIRECTORIES:
            urls[slug] = reverse(DIRECTORIES[slug])
        elif statuses.get(RENAMES[slug]) == 'published':
            urls[slug] = reverse('page_detail', args=[RENAMES[slug]])
    return urls


def repair_legacy_links(html):
    """Fix links on display only. Keep the editor's source, link text and fragments intact."""
    urls = destinations(m['slug'] for m in _OLD_HREF.finditer(html))
    if not urls:
        return html

    def replace(match):
        url = urls.get(match['slug'])
        if url and match['slug'] == 'tiki-listpagesphp':
            label = re.match(r"""["']>([^<]+)</a>""", html[match.end():match.end() + 100])
            if label:
                term = _SEARCH_LABELS.get(label[1])
                if label[1] == 'in the title' and html.endswith('Holick ', 0, match.start()):
                    term = 'Holick'
                if term:
                    url = reverse('search_page') + '?q=' + term
        return match['prefix'] + url if url else match[0]

    return _OLD_HREF.sub(replace, html)


# Tiki links sometimes retained a space between the markup and the URL.
# "%20https://..." resolves relative to the article rather than to the source.
_EXTERNAL_HREF = re.compile(
    r"""(<a\b[^<>]*?\shref=["'])(?:%20|\xa0)*(https?://[^"'<>\s]+)(?=["'])""", re.I
)
_TRAILING_PADDING = re.compile(r'(?:%20)+$')
_RECORD_URL = re.compile(
    r'https?://(?:(?:dx\.)?doi\.org/10\.\d{4,9}/.+|'
    r'(?:www\.ncbi\.nlm\.nih\.gov/pubmed|pubmed\.ncbi\.nlm\.nih\.gov)/\d+|'
    r'www\.sciencedirect\.com/science/article/(?:abs/)?pii/\w+|'
    r'clinicaltrials\.gov/(?:ct2/show|study)/NCT\d+)$', re.I
)


def repair_padded_links(html: str) -> str:
    """Remove import padding on display. Keep spaces inside paths, queries and fragments."""
    if '%20' not in html and '\xa0' not in html:
        return html

    def clean(match):
        prefix, url = match.groups()
        if url.endswith('%20') and '?' not in url and '#' not in url:
            target = _TRAILING_PADDING.sub('', url)
            ends_path = target.lower().endswith(('/', '.html', '.htm', '.pdf', '.php', '.aspx'))
            if ends_path or _RECORD_URL.fullmatch(target):
                url = target
        return prefix + url

    return _EXTERNAL_HREF.sub(clean, html)
