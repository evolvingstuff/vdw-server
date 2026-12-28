# Reading attached PDFs with Claude and Ask AI

Use Deployment Manager option **3 · Deploy Code from Local** to rebuild the server with the PDF reader. The existing endpoint stays at `https://vitamindwiki.com/mcp`. No PDF import, additional API key, or database change is needed.

## Check it after deployment

In Claude, start a fresh chat with the VitaminDWiki connector enabled. If Claude cannot see `list_pdfs` and `read_pdf`, refresh or reconnect the existing connector and try a new chat. A chat with only a web link and no connector cannot use these tools. VitaminDWiki’s own Ask AI panel gets them from the same server when reloaded.

Try this request in either chat.

> Use VitaminDWiki to list the PDFs attached to https://vitamindwiki.com/pages/suicide-associated-with-low-vitamin-d-many-studies/ and read suicide-feb-2023.pdf through the last page. Give the title, page count and a finding with its PDF page number and a link. Tell me if any part was unreadable.

At the time of testing, the article linked six distinct PDFs. Check that the chat used both tools and that the cited passage matches the linked PDF. PDF page 1 is the first page of the file, even if the journal prints a different number. Try one paper at a time for long reviews. Ask AI allows ten rounds of tool calls per question.

## How it works

- `list_pdfs(id)` checks the full published article for links to VitaminDWiki-hosted PDFs. Use the article slug or a compact `page:123` ID. Repeat with `offset=next_offset` while present for more than 40 results. A listing alone does not check file availability.
- `read_pdf(id, pdf_id)` checks the article and attachment again, then returns extracted text with page numbers and links. Repeat with the same IDs, `page=next_page` and `offset=next_offset` until the continuation fields disappear. A long page can span calls.
- Downloads happen on demand. Each worker caches extracted text for up to an hour for up to 12 files. Drafts and pages flagged for deletion are excluded. The tools accept no arbitrary download URLs and follow no redirects.
- Files over 16 MiB, 300 pages, or 2 MiB of extracted text exceed the reader’s limits. Passwords, missing files and timeouts can also prevent a read. The reader extracts embedded text only. Check figures, scanned pages and complex tables in the original file.
