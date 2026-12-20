"""Compare daily Plausible ZIP exports locally. See docs/traffic-report.md."""

import argparse
import csv
from dataclasses import dataclass, field
from datetime import date, timedelta
from io import TextIOWrapper
from pathlib import Path
import statistics
from zipfile import BadZipFile, ZipFile

from django.template import Context, Engine

GOALS = ('Research link clicked', 'Article link clicked', 'Newsletter link clicked',
         'Citation copied', 'Outbound Link: Click')
DAY = timedelta(days=1)


@dataclass(frozen=True)
class Daily:
    visits: int
    views: int
    bounce: float


@dataclass
class Export:
    days: dict
    sources: list
    goals: dict
    entries: list
    channels: dict = field(default_factory=dict)

    @property
    def span(self):
        return min(self.days), max(self.days)


def rows(archive, name):
    if name not in archive.namelist():
        return []
    with archive.open(name) as raw, TextIOWrapper(raw, encoding='utf-8-sig', newline='') as text:
        return list(csv.DictReader(text))


def load_export(path, google=False):
    with ZipFile(path) as archive:
        days = {}
        for row in rows(archive, 'visitors.csv'):
            try:
                day = date.fromisoformat(row['date'])
            except ValueError:
                raise ValueError('Use a daily export covering complete days, not an hourly export.') from None
            item = Daily(int(row['visits']), int(row['pageviews']), float(row['bounce_rate']))
            if day in days or min(item.visits, item.views) < 0 or not 0 <= item.bounce <= 100:
                raise ValueError(f'Duplicate or invalid daily data for {day}')
            days[day] = item
        if not days or len(days) != (max(days) - min(days)).days + 1:
            raise ValueError(f'{path.name} needs consecutive daily rows in visitors.csv')
        sources = rows(archive, 'sources.csv')
        names = {r['name'] for r in sources}
        if google and names != {'Google'}:
            raise ValueError(f'{path.name} must be filtered to Source = Google')
        if not google and names == {'Google'}:
            raise ValueError(f'{path.name} looks Google-only. Use --google for this file.')
        goals = {r['name']: (int(r['unique_conversions']), int(r['total_conversions']))
                 for r in rows(archive, 'conversions.csv') if r['name'] in GOALS}
        channels = {r['name']: int(r['visitors']) for r in rows(archive, 'channels.csv')}
        return Export(days, sources, goals, rows(archive, 'entry_pages.csv'), channels)


def merge(exports):
    days = {}
    for export in exports:
        for day, value in export.days.items():
            if days.setdefault(day, value) != value:
                raise ValueError(f'Conflicting data for {day}. Check date ranges and source filters.')
    return days


def number(value):
    if value is None:
        return '—'
    return f'{int(value):,}' if value == int(value) else f'{value:,}'


def change(before, after):
    if not before or after is None:
        return '—'
    return f'{100 * (after / before - 1):+.1f}%'


def summarize(days):
    visits = sum(d.visits for d in days)
    views = sum(d.views for d in days)
    typical = statistics.median(d.visits for d in days)
    return {
        'Visits': visits,
        'Pageviews': views,
        'Pages per visit': views / visits if visits else None,
        'Median visits per day': typical,
        'Estimated non-bounce visits': round(sum(d.visits * (100 - d.bounce) / 100 for d in days)),
        'Visits on flagged days': sum(d.visits for d in days if flagged(d, typical)),
    }


def flagged(item, median):
    return (item.visits >= max(100, 3 * median) and item.bounce >= 94
            and item.views <= item.visits * 1.3)


def range_label(span):
    return ' – '.join(d.strftime('%b %d, %Y') for d in span)


def acquisition(exports, spans):
    # Visitor counts cannot be summed across days, sources or overlapping exports.
    windows = []
    for span in spans:
        exact = next((e for e in exports if e.span == span), None)
        values = {}
        if exact:
            values.update(exact.channels)
            for row in exact.sources:
                if row['name'] in ('Google', 'DuckDuckGo', 'Bing', 'substack'):
                    values[row['name'] + ' (source)'] = int(row['visitors'])
        windows.append(values)
    for name in ('Organic Search', 'Google (source)', 'DuckDuckGo (source)', 'Bing (source)',
                 'Email', 'substack (source)', 'Organic Video', 'Organic Social', 'Referral',
                 'AI Assistants', 'Direct'):
        left, right = (w.get(name) for w in windows)
        if left is not None or right is not None:
            yield name, number(left), number(right), change(left, right)


def compare(exports, spans, label):
    daily = merge(exports)
    windows = []
    actions = []
    for start, end in spans:
        days = [start + DAY * i for i in range((end - start).days + 1)]
        missing = next((d for d in days if d not in daily), None)
        if missing:
            raise ValueError(f'{label} missing {missing}. Supply complete exports for both periods.')
        series = [daily[d] for d in days]
        totals = summarize(series)
        typical = totals['Median visits per day']
        windows.append({
            'totals': totals,
            'bars': [(str(d), daily[d].visits, flagged(daily[d], typical)) for d in days],
        })
        # The export has no daily conversions. Never prorate a larger report.
        exact = next((e for e in exports if e.span == (start, end)), None)
        actions.append(exact.goals if exact else {})
    before, after = [window['totals'] for window in windows]
    metrics = []

    def display(name, value):
        if name == 'Pages per visit' and value is not None:
            return f'{value:.2f}'
        return number(value)

    for name, left in before.items():
        right = after[name]
        metrics.append((name, display(name, left), display(name, right), change(left, right)))
    goals = []
    for goal in GOALS:
        cells = []
        for action, window in zip(actions, windows):
            visits = window['totals']['Visits']
            if goal not in action:
                cells.append('—')
                continue
            unique, events = action[goal]
            rate = f'{100 * events / visits:.2f}' if visits else '—'
            cells.append(f'{unique:,} / {events:,} / {rate}')
        goals.append((goal, *cells))
    peak = max(1, max(v for w in windows for _, v, _ in w['bars']))
    for window in windows:
        window['bars'] = [(d, number(v), warn, round(v * 100 / peak)) for d, v, warn in window['bars']]
    return {'label': label, 'metrics': metrics, 'windows': windows, 'goals': goals}


def check_traffic(exports):
    daily = merge(exports)
    median = statistics.median(item.visits for item in daily.values())
    spikes = [(str(day), item.visits, f'{item.views / item.visits:.2f}', f'{item.bounce:g}%')
              for day, item in daily.items() if flagged(item, median)]
    sources = []
    for export in exports:
        for row in export.sources:
            if (int(row['visitors']) >= 100 and float(row['bounce_rate']) >= 98
                    and float(row['visit_duration']) <= 3):
                sources.append((row['name'], range_label(export.span), number(int(row['visitors'])),
                                row['bounce_rate'], row['visit_duration']))
    ordered = sorted(spikes, key=lambda x: -x[1])
    return {'median': number(median), 'spikes': [(day, number(n), v, b) for day, n, v, b in ordered], 'sources': sources,
            'span': range_label((min(daily), max(daily)))}


def google_entries(exports):
    result = []
    for export in sorted(exports, key=lambda e: e.span, reverse=True):
        counts = [(row['name'], int(row['total_entrances'])) for row in export.entries]
        # Only public article paths. Do not include arbitrary search or campaign strings.
        articles = [(path, count) for path, count in counts if path.startswith('/pages/')
                    and path != '/pages/recent/' and path.count('/') == 3 and path.endswith('/')
                    and not any(mark in path for mark in '?#')]
        result.append({'period': range_label(export.span), 'top': sorted(articles, key=lambda x: -x[1])[:8],
                       'shown': number(sum(v for _, v in counts)),
                       'total': number(sum(d.visits for d in export.days.values()))})
    return result


def report(site, google=(), days=28, after=None):
    if not 1 <= days <= 366:
        raise ValueError('Choose between 1 and 366 days per period')
    width = days * DAY
    after = after or (max(merge(site)) + DAY - width)
    spans = [(after - width, after - DAY), (after, after + width - DAY)]
    groups = [compare(site, spans, 'All traffic')]
    if google:
        groups.insert(0, compare(google, spans, 'Google'))
    context = {'days': days, 'periods': list(map(range_label, spans)), 'groups': groups,
               'acquisition': list(acquisition(site, spans)),
               'review': check_traffic(site), 'entries': google_entries(google)}
    template = Engine(dirs=[Path(__file__).parent]).get_template('traffic_report.html')
    return template.render(Context(context, use_l10n=False, use_tz=False))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--site', nargs='+', type=Path, required=True, help='All-traffic ZIP file(s)')
    parser.add_argument('--google', nargs='+', type=Path, default=[], help='Google-filtered ZIP file(s)')
    parser.add_argument('--days', type=int, default=28, help='Days in each period (default 28)')
    parser.add_argument('--after', type=date.fromisoformat, help='Start of second period (YYYY-MM-DD)')
    parser.add_argument('--output', type=Path, default=Path('tmp/traffic-report.html'))
    args = parser.parse_args()
    try:
        if args.output.suffix.lower() != '.html':
            raise ValueError('Choose an .html output file')
        html = report([load_export(p) for p in args.site], [load_export(p, google=True) for p in args.google],
                      args.days, args.after)
        args.output.parent.mkdir(exist_ok=True, parents=True)
        args.output.write_text(html, encoding='utf-8')
    except (BadZipFile, OSError, ValueError, KeyError, csv.Error) as exc:
        parser.error(str(exc))
    print(f'Private report written to {args.output.resolve()}')


if __name__ == '__main__':
    main()
