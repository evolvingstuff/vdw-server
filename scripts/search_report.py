"""Build a private VitaminDWiki report from Search Console ZIPs. See docs/search-report.md."""

import argparse
import csv
import math
import re
from dataclasses import dataclass
from datetime import date, timedelta
from io import TextIOWrapper
from pathlib import Path
from zipfile import BadZipFile, ZipFile

from django.template import Context, Engine, Library

DAY = timedelta(days=1)
ROOT = Path(__file__).resolve().parents[1]
SITE = 'https://vitamindwiki.com'
BRAND = ('vitamindwiki', 'vitamin d wiki')
filters = Library()


@filters.filter
def number(value, decimals=0):
    return f'{value:,.{decimals}f}' if value is not None else '—'


@dataclass(frozen=True)
class Metrics:
    clicks: int
    impressions: int
    position: float | None

    @property
    def ctr(self):
        return 100 * self.clicks / self.impressions if self.impressions else None

    @property
    def weighted(self):
        return self.impressions * (self.position or 0)

    def earlier(self, recent):
        clicks = self.clicks - recent.clicks
        impressions = self.impressions - recent.impressions
        if not 0 <= clicks <= impressions or not impressions:
            return None
        # Only subtract additive counts. The exported positions are rounded averages.
        return Metrics(clicks, impressions, None)


@dataclass
class Export:
    daily: dict
    pages: dict
    queries: dict
    devices: dict
    search_type: str

    @property
    def start(self):
        return min(self.daily)

    @property
    def end(self):
        return max(self.daily)


def read_rows(archive, name, headers):
    if archive.namelist().count(name) != 1:
        raise ValueError(f'Expected one {name} in the Search Console ZIP')
    with archive.open(name) as raw, TextIOWrapper(raw, encoding='utf-8-sig', newline='') as text:
        reader = csv.DictReader(text)
        if reader.fieldnames != headers:
            raise ValueError(f'{name} needs standard English columns. Export one period per ZIP.')
        for row in reader:
            if None in row or None in row.values():
                raise ValueError(f'Incomplete row in {name} at line {reader.line_num}')
            yield row


def load_table(archive, name, column):
    entries = {}
    for row in read_rows(archive, name, [column, 'Clicks', 'Impressions', 'CTR', 'Position']):
        key = row[column]
        if column == 'Date':
            key = date.fromisoformat(key)
        if not key or key in entries:
            raise ValueError(f'Empty or duplicate label in {name}')
        clicks, impressions = int(row['Clicks']), int(row['Impressions'])
        position = float(row['Position']) if impressions else None
        if not 0 <= clicks <= impressions or (impressions and (not math.isfinite(position) or position < 1)):
            raise ValueError(f'Invalid counts or position in {name}')
        entries[key] = Metrics(clicks, impressions, position)
    return entries


def load_export(path):
    with ZipFile(path) as archive:
        filters = list(read_rows(archive, 'Filters.csv', ['Filter', 'Value']))
        settings = {row['Filter']: row['Value'] for row in filters}
        if (len(filters) != 2 or set(settings) != {'Date', 'Search type'}
                or settings['Search type'] not in ('Web', 'Web (text-based)')):
            raise ValueError('Use Web search with no filters other than the date range')
        daily = load_table(archive, 'Chart.csv', 'Date')
        if not daily or (max(daily) - min(daily)).days + 1 != len(daily):
            raise ValueError('Chart.csv needs consecutive daily dates')
        pages = load_table(archive, 'Pages.csv', 'Top pages')
        if not pages or any(not url.startswith(SITE + '/') for url in pages):
            raise ValueError(f'Use the {SITE}/ property in Search Console')
        return Export(daily, pages, load_table(archive, 'Queries.csv', 'Top queries'),
                      load_table(archive, 'Devices.csv', 'Device'), settings['Search type'])


def combine(exports):
    """Accept one period, contiguous periods, or a recent slice of a longer period."""
    if len(exports) == 1:
        recent = exports[0]
        return recent.daily, recent, None, False
    if len(exports) != 2:
        raise ValueError('Choose one or two Search Console ZIPs')
    older, recent = sorted(exports, key=lambda e: (e.end, e.start))
    if older.search_type != recent.search_type:
        raise ValueError('Use the same search type for both ZIPs')
    nested = older.end == recent.end and older.start < recent.start
    if nested:
        if any(older.daily[day] != value for day, value in recent.daily.items()):
            raise ValueError('Conflicting daily values in overlap. Re-export both periods together.')
    elif older.end + DAY != recent.start:
        raise ValueError('Choose adjacent periods or a shorter period ending on the same day as the longer one')
    return older.daily | recent.daily, recent, older, nested


def total(days):
    clicks = sum(d.clicks for d in days)
    impressions = sum(d.impressions for d in days)
    position = sum(d.weighted for d in days) / impressions if impressions else None
    return Metrics(clicks, impressions, position)


def period(start, end):
    return f'{start:%b %d, %Y} – {end:%b %d, %Y}'


def comparison(daily, days, end):
    first = end - (2 * days - 1) * DAY
    if first < min(daily) or end > max(daily):
        return None
    spans = []
    for start in (first, first + days * DAY):
        values = [daily[start + i * DAY] for i in range(days)]
        spans.append({'label': period(start, start + (days - 1) * DAY), 'metrics': total(values)})
    before, after = [span['metrics'] for span in spans]
    change = (after.clicks / before.clicks - 1) * 100 if before.clicks else None
    return {'days': days, 'spans': spans, 'declined': after.clicks < before.clicks,
            'change': f'{change:+.1f}%' if change is not None else '—'}


def compare_rows(current, earlier, nested, scale):
    result = []
    for key, value in current.items():
        previous = earlier.get(key)
        if nested and previous:
            previous = previous.earlier(value)
        pace = previous.clicks * scale if previous else None
        result.append({
            'name': key, 'clicks': value.clicks, 'impressions': value.impressions,
            'ctr': value.ctr, 'position': value.position, 'pace': pace,
            'prior_impressions': previous.impressions * scale if previous else None,
            'prior_ctr': previous.ctr if previous else None,
            'change': value.clicks - pace if previous else None,
        })
    return result


def build_context(exports, days=28, after=None):
    daily, recent, older, nested = combine(exports)
    if not 1 <= days <= 366:
        raise ValueError('Choose 1 to 366 days per period')
    end = after + (days - 1) * DAY if after else recent.end
    primary = comparison(daily, days, end)
    if not primary and (after or days != 28):
        raise ValueError('Missing daily dates for the requested comparison')
    comparisons = [primary] if primary else []
    width = len(recent.daily)
    if width != days or end != recent.end:
        whole = comparison(daily, width, recent.end)
        if whole:
            comparisons.append(whole)

    baseline = ''
    scale = 1
    if older:
        prior_days = (recent.start - older.start).days
        baseline = period(older.start, recent.start - DAY)
        scale = width / prior_days

    def rows(name):
        return compare_rows(getattr(recent, name), getattr(older, name) if older else {}, nested, scale)

    pages, queries, devices = rows('pages'), rows('queries'), rows('devices')
    for page in pages:
        # Only give the browser clickable URLs for clean public article paths.
        path = page['name'][len(SITE):]
        page['article'] = bool(re.fullmatch(r'/pages/[\w-]+/', path)) and path != '/pages/recent/'
        if page['article']:
            page['url'] = SITE + path
            page['name'] = path.split('/')[2].replace('-', ' ')
        else:
            page['name'] = path
    articles = [p for p in pages if p['article']]
    opportunities = [p for p in articles if p['clicks'] and p['impressions'] >= 100
                     and p['position'] <= 20 and p['ctr'] < 2]
    zero = [q for q in queries if not q['clicks'] and q['impressions'] >= 100]
    declines = [p for p in articles if p['change'] is not None and p['change'] <= -5]
    weekly = []
    for offset in reversed(range(len(daily) // 7)):
        last = recent.end - 7 * offset * DAY
        metrics = total([daily[last - i * DAY] for i in range(7)])
        weekly.append({'label': period(last - 6 * DAY, last), 'clicks': metrics.clicks,
                       'impressions': metrics.impressions, 'recent': last - 6 * DAY >= recent.start})
    peak = max((w['clicks'] for w in weekly), default=0) or 1
    for week in weekly:
        week['height'] = round(100 * week['clicks'] / peak, 2)
    sections = [
        ('Site name', 'Check the two exact spellings in Search Console. Compare devices and countries to see '
         'whether fewer people saw the result or fewer chose it.', [q for q in queries if q['name'] in BRAND]),
        ('Articles worth investigating', 'At least 100 impressions, average position 20 or better, at least one '
         'click and CTR below 2%. Filter by the exact page in Search Console and inspect its queries first.',
         sorted(opportunities, key=lambda r: -r['impressions'])[:6]),
        ('Queries with no clicks', 'The five most visible zero-click queries with at least 100 impressions. '
         'Check which pages appeared and whether the intent fits the site before considering any edits.',
         sorted(zero, key=lambda r: -r['impressions'])[:5]),
        ('Top article destinations', 'Preserve these URLs and check that readers can reach the cited sources.',
         sorted((p for p in articles if p['clicks']), key=lambda r: -r['clicks'])[:5]),
    ]
    if older:
        sections.append(('Articles losing clicks', 'Up to five articles at least five clicks below the earlier '
                         'pace. Compare impressions and CTR before drawing conclusions.',
                         sorted(declines, key=lambda r: r['change'])[:5]))
    sections.append(('Devices', 'Compare how often readers saw and clicked a result on each device.', devices))
    return {
        'span': period(recent.start, recent.end), 'width': width, 'summary': total(list(recent.daily.values())),
        'history': period(min(daily), max(daily)), 'weeks': weekly, 'comparisons': comparisons,
        'weekly_span': period(recent.end - (7 * len(weekly) - 1) * DAY, recent.end) if weekly else '',
        'baseline': baseline, 'nested': nested, 'sections': sections,
        'explorer': {'Pages': pages, 'Queries': queries},
    }


def report(exports, days=28, after=None):
    engine = Engine(dirs=[ROOT / 'scripts'])
    engine.template_builtins.append(filters)
    template = engine.get_template('search_report.html')
    return template.render(Context(build_context(exports, days, after), use_l10n=False, use_tz=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('exports', nargs='+', type=Path, help='One or two Google Search Console CSV ZIPs')
    parser.add_argument('--days', type=int, default=28, help='Site comparison window (default 28 days)')
    parser.add_argument('--after', type=date.fromisoformat, help='First day of the later site window (YYYY-MM-DD)')
    parser.add_argument('--output', type=Path, default=ROOT / 'docs/audience/search-report.html')
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != '.html':
            raise ValueError('Choose an .html output file')
        html = report([load_export(path) for path in args.exports], args.days, args.after)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(html, encoding='utf-8')
    except (BadZipFile, OSError, ValueError, OverflowError, csv.Error) as exc:
        parser.error(str(exc))
    print(f'Private report written to {args.output.resolve()}')


if __name__ == '__main__':
    main()
