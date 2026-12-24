"""Clean obsolete Tiki placeholders in AI responses, never in stored articles."""

import re

from django.urls import reverse

_FILE_ID = r'tiki-download_file\.php\?fileId=\d+'
_OLD_URL = r'(?:(?:https?|httl)://)?(?:www\.)?vitamindwiki\.com/' + _FILE_ID
_FILE = re.compile(
    rf'<span><span>\[{_FILE_ID}\]</span></span>|\[{_FILE_ID}\]'
    rf'|(?<=\])\({_OLD_URL}\)'
    rf'|<a href="{_OLD_URL}">(?P<label>[^<>]+)</a>'
    rf'|\{{MEDIAPLAYER\(mp3="{_FILE_ID}"\)/\}}'
    rf'|^{_OLD_URL}\|', re.I | re.M
)
_CATEGORY = re.compile(
    r'\{category(?:[ (][^{}\r\n]*)?\}(?:\{category\})?'
    # Some imported macros end mid-line or split before the final properties.
    r'|^\{category id="\d+(?:\+\d+)*"(?:[ \t]+\w+="[^"\r\n]*")+[ \t]*'
    r'(?:\s+one="[yn]"(?: showTitle="[yn]")?\})?(?=\r?$)', re.I | re.M
)
_PAIR = re.compile(
    r'(?:pages listed|items|studies) in both (?:the )?categories +(.{1,100}?) +and +(.{1,100}?)'
    r'(?: are listed here)?[:. ]*$', re.I
)


def clean_imports(text, tags):
    """Only restore a joint topic link if both names match this page's current topics."""
    lower = text.lower()
    if 'tiki-download_file.php' in lower:
        # Tiki file IDs have no reliable mapping to the PDFs elsewhere on the page.
        def unavailable(match):
            note = '[Legacy file link unavailable]'
            if match['label']:
                return f"{match['label']} {note}"
            if match[0].startswith('('):
                return ' ' + note
            return note + ' ' if match[0].endswith('|') else note

        text = _FILE.sub(unavailable, text)
    if '{category' not in lower:
        return text

    by_name = {t.name.casefold(): t.slug for t in tags}

    def replace(match):
        # Read only the preceding heading. Old numeric category IDs are unrelated to Django IDs.
        before = text[max(0, match.start() - 400):match.start()].rstrip()
        heading = re.sub(r'<[^>]*>', '', before.rsplit('\n', 1)[-1])
        pair = _PAIR.search(heading)
        if pair:
            first, second = (by_name.get(name.casefold()) for name in pair.groups())
            if first and second and first != second:
                url = reverse('tag_pages', args=[first])
                return f'[Browse both topics together]({url}?and={second})'
        return '[Legacy list unavailable. See the page topics.]'

    return _CATEGORY.sub(replace, text)
