# Local search visibility checks

Run this check after template changes or a local archive refresh. From the repository root, with the existing Django environment configured, run

```sh
.venv/bin/python -m scripts.seo_report
```

Open `docs/audience/seo-report.html`. The adjacent `seo-report.json` contains the same findings for automation. Both files are private and replaced each run. To keep a separate report and include high-traffic articles, use

```sh
.venv/bin/python -m scripts.seo_report \
  --search ~/Downloads/recent.zip \
  --sample-size 100 \
  --output docs/audience/seo-extended.html
```

Use a single unfiltered Web performance CSV ZIP as described in the [Search Console report guide](search-report.md). The optional ZIP adds up to five article paths by clicks and five by impressions. Only clean VitaminDWiki article paths qualify. The output contains selected paths and reasons, without query data or individual traffic figures.

## Coverage

- The command opens the project’s local `db.sqlite3` read-only and builds a temporary sitemap using the project’s generator. It compares every published article path against that sitemap and checks the homepage, directories, recent links, duplicate entries, unexpected origins and the local robots rules.
- Page checks render the homepage, recent directory, first three recent articles and a stable sample of six archive articles by default. Use `--sample-size` from 1 to 500. The archive selection uses the same URL ordering as the manual site checker. Each selected path is checked once.
- The report shows the latest public article update in the local database. This date can predate the Search Console export. A search-only path missing locally is marked unavailable. Verify its current status before considering a repair.
- These checks call Django views directly. They do not contact the live site, search service or media storage. They cannot verify deployed headers, proxy behavior, actual Google indexing, or how a crawler interprets every robots rule. The existing Deployment Manager release checks are unchanged.

## Reading the result

Exit code **0** means no technical failures. Review notes and unavailable search URLs can still appear. Exit code **1** indicates a site or page failure in a completed report. Invalid input produces a command error. Check the generated timestamp before relying on an earlier output file.

Investigate sitemap mismatches, blocked URLs, missing titles, canonical errors, broken page responses and missing search controls first. Review headings, descriptions, social previews and structured data separately. Look at the latest copy before recommending any editorial change. A missing description alone does not tell you how a result appeared or why traffic changed.

For a repeatable comparison, keep the same ZIP and sample size and use a new output filename. Compare the same paths across runs because newly published pages can change the sample.
