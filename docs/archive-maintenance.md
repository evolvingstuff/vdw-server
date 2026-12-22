# Reader navigation and archive maintenance

## Search

The header uses a GET form for the existing full results page. Enter follows a highlighted suggestion when present. Otherwise Enter submits the query. Escape, Tab, clicking outside, and editing or clearing the field dismiss old suggestions and invalidate outstanding requests. The header uses the existing search API. No new analytics events or query logging were added.

## Article images

The display layer reads `pages/image_sizes.json` once per process. Each entry maps an exact public attachment path to the image's intrinsic width and height. Article requests never fetch image headers. Author-specified numeric widths are preserved, and the existing responsive CSS scales the height. Images with an existing height, percentage width, responsive source list, unrecognized host or unknown size are left alone. No chart is resized on disk.

From the repository root, check coverage with `.venv/bin/python scripts/image_sizes.py`. The command uses the published rows in the local database read-only. It can merge successful measurements from the local cache into the tracked manifest. To measure new images, run

```sh
.venv/bin/python scripts/image_sizes.py --fetch --limit 100
```

Omit the limit to check all remaining candidates. Only the site's own public CDN receives requests. A 4 KiB header is usually enough. A second request can read up to 64 KiB. Successful checks are cached in the private `docs/audience/image-checks.json`. Repeated failures are excluded from the manifest. To refresh a replaced file that kept the same name, remove its entry from both the manifest and local cache before measuring again. Review the manifest diff before deployment. The generator is an offline maintenance command and new uploads need a subsequent run.

## Responsive copies

The header chooses a lossless WebP copy based on display width and pixel density. The PNG remains the fallback. Regenerate the five sizes from the checked-in original with `.venv/bin/python -m scripts.responsive_images --logo`.

For a large article image, use a trusted local copy of the exact public attachment. The folder should mirror the CDN paths. For example, with the original at `/path/to/attachments/jpg/gominak-2012.jpg`, run

```sh
.venv/bin/python -m scripts.responsive_images --attachments /path/to/attachments jpg/gominak-2012.jpg
```

The generator never contacts storage. It checks the path and measured dimensions, but those cannot establish that a local image has the right content. Verify the original and check chart labels on the smaller versions before committing files in `pages/static/pages/images/responsive/`. Only explicitly named keys are processed. Animated images, GIFs, embedded color profiles, very large images and copies saving less than 15% are skipped. Treat changed originals as replacements and retire the old copies for that key before packaging new ones.

Only packaged variants are offered to browsers. The display code preserves the original source and opens it for closer inspection. It skips custom sizing, existing responsive markup and unmeasured images. Restart the local process to pick up changed files. Deployment Manager includes tracked static assets through the usual workflow.

## Link audit

Run `.venv/bin/python -m scripts.link_audit` to rebuild the private `docs/audience/link-audit.html` from the local database. To include saved attachment evidence when available, run

```sh
.venv/bin/python -m scripts.link_audit \
  --inventory docs/audience/attachment-keys.json \
  --checks docs/audience/attachment-checks.json \
  --images docs/audience/image-checks.json
```

The optional inventory is a JSON array of S3 object keys from the existing read-only `helper_functions.link_review.list_attachment_keys_from_s3` helper. The optional checks file maps full CDN URLs to arrays whose first value is the numeric HTTP status. Use recent evidence. These inputs and the report stay out of Git and Docker builds.

The report counts occurrences in published article bodies, grouped by address and source article. It checks article and topic paths, static fragment targets, malformed links, local file references and incomplete DOI addresses. A missing path in a snapshot or a missing static anchor needs live confirmation. The audit does not crawl arbitrary external websites or execute article scripts. Repeated IDs such as bookmarks can be independent on different pages. A resolver redirect confirms a registered DOI, not the paper's meaning or full-text availability.

## Rules for repairs

- Topic links are normalized only when removing an old category label leaves one matching populated topic in the existing topic index. A cold index leaves the original link intact. No permanent redirects are added.
- `pages/verified_references.json` lists checked repairs. For split and quoted DOI links, verify the exact visible identifier at the DOI resolver. For moved attachments, require a missing old URL, a unique identical filename in the public inventory, the expected file type and a successful request to the replacement. The PDF list covers standalone image tags whose targets have verified PDF headers.
- The changes apply when rendering article pages and previews. They leave stored Markdown, titles, slugs, chart files and editorial text alone. Revert a disputed reference by removing the corresponding entry and redeploying.

Run the Django tests and the two offline Chromium checks after changes.

```sh
.venv/bin/python manage.py test
.venv/bin/python tests/search_navigation.py
.venv/bin/python tests/mobile_reading.py
```
