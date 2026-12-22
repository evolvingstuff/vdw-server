# VitaminDWiki search performance

Run this report locally with the project's Python environment. It needs no API token, production access, Google Analytics installation or deployment. The original ZIPs stay on your computer. The HTML includes search terms and URLs, so keep the report private.

## Monthly review

1. Use the `https://vitamindwiki.com/` property. Export the Search Console performance report for Web search as a CSV ZIP. Use English column names and remove all filters except search type and date. Use completed days.
2. For the clearest monthly comparison, export the latest 28 full days and the immediately preceding 28 days as two separate files. Keep them in Downloads. The names here are examples.
3. From the repository root, run

```sh
.venv/bin/python scripts/search_report.py ~/Downloads/before.zip ~/Downloads/after.zip
```

Open `docs/audience/search-report.html` locally. The next run replaces this file. Use `--output docs/audience/search-january.html` to save another copy. Following an article link opens the public site. The report itself works offline and has no publishing controls.

For a longer trend, use the latest three months and a longer history **ending on the same date**. The script uses actual daily rows in Chart.csv, regardless of the date preset. Both files must agree on overlapping dates. If they conflict, export both again with the same end date. Partially overlapping, duplicate and separated periods are rejected.

One ZIP is enough to see the latest pages, queries and devices. With at least 56 daily rows, it also compares the last two 28-day periods. Row-level comparisons need two files because the ZIP contains only aggregate figures for each page and query.

## Check a release

For example, to compare two 14-day windows around a change where January 2 is the first full day after deployment, use

```sh
.venv/bin/python scripts/search_report.py ~/Downloads/history.zip --days 14 --after 2027-01-02
```

Supply complete daily coverage on both sides. The flags change only the first site-wide comparison. The header and detail lists always describe the entire most recent export. For page and query comparisons aligned to the release, export those exact windows separately. A second comparison appears when a full previous period equal in length to the recent export is available and differs from the selected comparison.

## Read the results

- Check the two site-name queries first. Falling impressions with stable click-through rate (CTR) and falling CTR with stable impressions call for different investigations. Check the exact query by device, country and landing page.
- For a candidate article, filter by its exact URL in Search Console and review its queries. Pages and queries in the ZIP are separate tables. Similar counts cannot establish a connection. Article labels are derived from clean public URL paths. Check current titles before drafting edits for Henry.
- The report flags articles with at least 100 impressions, average position of 20 or better, at least one click and under 2% CTR. It lists zero-click queries separately. These are screening choices. No traffic gain is assumed.
- Site totals come from Chart.csv. CTR uses total clicks divided by total impressions. Position is an impression-weighted estimate from rounded daily positions. Weeks end on the last export weekday and omit any partial first week.
- For two files with the same end date, the earlier baseline is the longer period minus the recent portion. Only exact labels in both tables are compared. Clicks and impressions are scaled to the newer period's length. Earlier CTR uses the unscaled counts. Missing rows, impossible residuals and undefined ratios are shown as a dash. A missing query or page can fall outside the exported rows even when it has traffic. Rows that disappeared entirely cannot be ranked as losses.
- Compare Google clicks with the [Plausible traffic report](traffic-report.md) over matching dates. Clicks and visits count different events. Check reader actions alongside volume. Neither report can isolate the effect of a release by itself.
