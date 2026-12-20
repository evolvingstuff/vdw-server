# VitaminDWiki traffic and reader actions

## One-time Plausible setup

In **vitamindwiki.com → Site settings → Goals**, add these four custom event goals. Keep the event names and displayed names exactly as written so the export rows match. Check for existing goals first. No API key, new analytics service or tracking pixel is required.

| Event name | What it counts |
| --- | --- |
| `Research link clicked` | A click in the page body on a recognized DOI, PubMed, PMC, ClinicalTrials.gov or selected journal article link. |
| `Article link clicked` | A click in one article’s body on a different article address. Excludes the contents list, topic links, previews, recent pages and navigation. |
| `Newsletter link clicked` | A click in the page body on Henry’s `hlahore.substack.com` site, including individual posts. |
| `Citation copied` | A successful clipboard write of the wiki citation. Failed writes, manual selections and ordinary link copies are excluded. |

Click counts measure intent. They cannot confirm that a destination loaded, that someone read a paper, or that someone subscribed. The research list is conservative. Local PDFs and unrecognized publishers can be missed. Check the path rules in `pages/static/pages/js/reader_events.js` when adding sources.

The site already tracks outbound clicks. Some research and newsletter clicks will count in both their own goal and that broader goal. Never sum these rows. Additional events count toward [Plausible usage](https://plausible.io/docs/custom-event-goals). The new calls use `interactive: false` to preserve the [existing bounce calculation](https://plausible.io/docs/metrics-definitions). A second pageview still counts normally.

The browser sends fixed goal names with the current page context. It adds no custom properties to these goals. The [request filter](https://plausible.io/docs/script-extensions) strips fragments and all query parameters except `utm_source`, `utm_medium`, `utm_campaign`, `utm_content`, `source` and `ref` on the current page. It removes queries and fragments from referrers and automatic destination URL properties. Public URL paths remain visible in reports. Keep campaign labels generic and free of personal information, symptoms and test values. Staff preview pages omit the browser tracker.

## Collect comparable periods

1. Record the deployment date, goal activation date and any campaign dates. Verify the goals on the live dashboard after deployment. Filter a goal by **Page** to see where readers took the action. Use the Google source filter to inspect search traffic separately.
2. Choose equal periods of complete days in Plausible’s site time zone. Use the first full day after a change as the start of the later period. For a deployment partway through a day, note the partial exposure in the earlier window. For the new goals, start a fresh baseline after tracking is active and compare two fully instrumented periods.
3. Export the ZIP for each period with no filters. Repeat with just **Source = Google** for Google-specific numbers. Keep the original ZIPs outside the repository. The filenames below are examples.

From the repository root, run

```sh
.venv/bin/python scripts/traffic_report.py \
  --site ~/Downloads/site-before.zip ~/Downloads/site-after.zip \
  --google ~/Downloads/google-before.zip ~/Downloads/google-after.zip \
  --days 28
```

Open `tmp/traffic-report.html` locally. It works offline. The default file is replaced each time. Use `--output tmp/traffic-february.html` to keep another copy. Keep the report private.

- For a quick trend, use one longer ZIP per segment with at least 56 daily rows. The script compares the last two 28-day periods. Omit `--google` if you only have the all-traffic export.
- To anchor the comparison, add `--after YYYY-MM-DD` with the first day of the later period. Supply enough daily data on both sides. Use `--days 14` for two weeks on each side.
- Overlapping daily totals are counted once. Conflicting overlaps, hourly ZIPs and missing comparison dates stop the report. The ZIP cannot prove that a day is complete or identify every dashboard filter. Check both before export.
- Goals and acquisition rows require exports covering the exact periods. A dash means unavailable or undefined, including a comparison with a zero baseline. Only daily visit and pageview counts can be combined safely here.

## Read the report

Start with Google visits, pages per visit and the median daily volume. Compare research clicks per 100 visits with the raw counts. A visitor can click several times. The ZIP cannot establish what fraction of visits included either a research or article click without double counting. For a promotion, use a consistent campaign label and filter by that campaign in Plausible before judging its results.

Review the flagged days and sources in Plausible. The thresholds are screening choices shown in the report. Investigate the traffic mix and landing pages before considering exclusions. The report removes nothing. Avoid attributing changes to a release from a single comparison, especially when promotions or seasonal changes overlap.
