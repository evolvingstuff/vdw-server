"""Build a private offline review packet. See docs/editorial-review.md."""

import argparse
import csv
from hashlib import sha256
import json
from pathlib import Path
import re

ARTICLE = re.compile(r'https://vitamindwiki\.com/pages/[\w-]+/')
KINDS = ('Title', 'Description', 'Introduction', 'Link')
OUTPUT = Path(__file__).resolve().parents[1] / 'docs/audience/review.html'


def title_rows(path):
    """Adapt deployment-manager option 20. Never present blocked or failed rewrites."""
    with path.open(encoding='utf-8-sig', newline='') as source:
        rows = csv.DictReader(source)
        required = {'result', 'page_id', 'original_title', 'suggested_title', 'reason', 'url'}
        if not required.issubset(rows.fieldnames or []):
            raise ValueError('Expected a title review CSV from deployment-manager option 20')
        for row in rows:
            if row['result'] != 'rewrite':
                continue
            details = [row['reason'], row.get('check')]
            if row.get('slug_conflict') == 'yes':
                details.append('Possible URL conflict. Check before applying.')
            for key, label in [('tags_added', 'Possible new tags'), ('tags_removed', 'Tags at risk')]:
                if row.get(key):
                    details.append(f"{label} include {row[key]}.")
            yield dict(id=f"title-{int(row['page_id'])}", kind='Title', url=row['url'],
                       article=row['original_title'], original=row['original_title'],
                       proposed=row['suggested_title'], reason=' '.join(filter(None, details)))


def validate(item):
    kind = item['kind']
    if kind not in KINDS or not re.fullmatch(r'[a-z0-9][a-z0-9_-]*', item['id']):
        raise ValueError('Invalid kind or ID')
    for field in ('article', 'proposed', 'reason', 'original', 'url', 'placement', 'target',
                  'targetTitle', 'source'):
        value = item.get(field, '')
        if not isinstance(value, str) or (field in ('article', 'proposed', 'reason') and not value.strip()):
            raise ValueError(f'Invalid {field}')
    if not ARTICLE.fullmatch(item['url']):
        raise ValueError('Expected a VitaminDWiki article URL')
    if item.get('source') and not re.fullmatch(
            r'https://(pubmed\.ncbi\.nlm\.nih\.gov/\d+/|doi\.org/10\.[\w./()-]+)', item['source']):
        raise ValueError('Expected a PubMed or DOI source')
    if kind == 'Link':
        if (not ARTICLE.fullmatch(item['target']) or item['target'] == item['url']
                or not item['targetTitle'].strip()):
            raise ValueError('Invalid link destination')
    if kind in ('Link', 'Introduction') and not item.get('placement', '').strip():
        raise ValueError('Missing placement')
    if kind == 'Introduction' and not item['original'].strip():
        raise ValueError('Missing current opening')
    if kind == 'Title' and item['original'] != item['article']:
        raise ValueError('Original title must match article title')
    if item['original'].strip() == item['proposed'].strip():
        raise ValueError('Unchanged proposal')
    for name in ('clicks', 'impressions', 'entrances'):
        count = item.get(name)
        if count is not None and (type(count) is not int or count < 0):
            raise ValueError(f'Invalid {name}')


def render(packet):
    if not isinstance(packet, dict) or not isinstance(packet.get('context', ''), str):
        raise ValueError('Expected text for context')
    if not packet['items'] or not isinstance(packet['items'], list):
        raise ValueError('No suggestions to review')
    seen = set()
    for index, item in enumerate(packet['items'], 1):
        try:
            validate(item)
            if item['id'] in seen:
                raise ValueError('Duplicate ID')
            seen.add(item['id'])
        except (KeyError, ValueError, TypeError) as exc:
            raise ValueError(f'Item {index} — {exc}') from exc
    # A decision file belongs to exactly this set of drafts, including context and targets.
    data = json.dumps(packet, ensure_ascii=False, sort_keys=True, allow_nan=False)
    version = sha256(data.encode()).hexdigest()
    template = Path(__file__).with_suffix('.html').read_text(encoding='utf-8')
    return template.replace('__VERSION__', version).replace('__PACKET__', data.replace('<', r'\u003c'))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('drafts', type=Path, help='Private JSON packet or option 20 CSV')
    parser.add_argument('--output', type=Path, default=OUTPUT)
    args = parser.parse_args()
    try:
        if args.drafts.suffix.lower() == '.csv':
            packet = dict(context=f'Title review · {args.drafts.stem}', items=list(title_rows(args.drafts)))
        else:
            packet = json.loads(args.drafts.read_text(encoding='utf-8'))
        page = render(packet)
        if args.output.suffix.lower() != '.html':
            raise ValueError('Output must be an HTML file')
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(page, encoding='utf-8')
    except (KeyError, TypeError, ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))
    print(f"Wrote {len(packet['items'])} suggestions to {args.output}")


if __name__ == '__main__':
    main()
