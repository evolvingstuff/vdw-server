# Private editorial review

Open `docs/audience/review.html` in a browser. This single file contains the suggestions, any included traffic counts, and all the controls. It works offline. Following an article, citation or destination link opens a public page in another tab. The tool has no access to the site editor and never publishes a change.

## Reviewing with Henry

1. Keep the exact HTML file for this round. Give Henry a copy privately. Save it locally and open it in a browser with JavaScript enabled. Email previews may omit the controls.
2. Compare each draft with the snapshot. Use **Open article** to check the live version. **Read study** appears when a reference is included. A description is the captured page metadata, which may have been generated automatically. Search engines can display a different snippet.
3. Edit the proposed text directly, add an optional note and choose **Approve** or **Reject**. Editing the wording reopens a decision. **Restore draft** restores the suggested wording. **Mark pending** reopens a decision without discarding the edit.
4. **Next pending** skips decided items within the current filters. On a phone, use **Browse suggestions** for filters. The progress count covers the whole file.
5. Choose **Download decisions** before closing, even for a partial review. Send the latest JSON file back to Thomas privately. The browser may remember decisions locally, but changing browsers, moving the file or clearing storage can lose them.
6. Thomas can open the original HTML, choose **Load decisions**, and filter by **Approved**. Loading replaces the current session after confirmation. Save a download first if you want to retain another copy. Files from a different set of drafts will be refused.

Each exported suggestion includes its original and proposed text plus `decision.status`, `decision.text` and `decision.notes`. Only **Approved** indicates sign-off on the final wording in `decision.text`. The file is editable and has no signature. Confirm its provenance. Check for subsequent site edits, clinical review needs, working destinations and any conditions in the notes before separately applying changes. In particular, a title edit can affect derived tags. No database writes, URL changes, redirects or automatic application are part of this tool.

## Building another round

Keep inputs, reports and returned decisions private. The existing `docs/audience/` directory is excluded from Git and Docker builds. Keep each distributed HTML under its own filename so it remains available for the matching decisions. Running the generator again with the same output path replaces the HTML.

From the repository root, build a curated packet with

```sh
.venv/bin/python scripts/editorial_review.py docs/audience/drafts.json
```

Alternatively, use a CSV from option 20 in `deployment-manager.py`. Only rows marked `rewrite` are included. Inspect suggestions and warnings before sharing. CSV reviews do not include traffic metrics.

```sh
.venv/bin/python scripts/editorial_review.py tmp/title_review/REPLACE_WITH_FILENAME.csv \
  --output docs/audience/titles-round-2.html
```

A minimal curated JSON file looks like this.

```json
{
  "context": "Example snapshot only",
  "items": [
    {
      "id": "example-title",
      "kind": "Title",
      "article": "Example article",
      "url": "https://vitamindwiki.com/pages/example/",
      "original": "Example article",
      "proposed": "Example article with the study year",
      "reason": "Help readers distinguish two editions."
    }
  ]
}
```

- Give each item a unique lowercase ID using letters, digits, hyphens and underscores. Order the items as they should appear. Include only fields intended for the recipient. The full input is embedded in the HTML.
- Use `Title`, `Description`, `Introduction` or `Link`. Set `original` to the exact title, captured description, opening excerpt or existing link text. Use an empty string for a missing description or new link.
- For introductions and links, include `placement`. Links also require `target` (a full VitaminDWiki article URL) and `targetTitle`. The proposal edits only the anchor text.
- Optional `source` accepts a PubMed article or HTTPS DOI link. Optional `clicks`, `impressions` and `entrances` take nonnegative counts or null when missing. Put the measurement dates and filters in `context`. Counts belong to the article and can repeat across suggestions.
- Run `.venv/bin/python -m unittest vdw_server.tests.test_editorial_review` for input checks. With Playwright and Chromium installed, run `.venv/bin/python tests/editorial_review_ui.py` for the offline handoff test.
