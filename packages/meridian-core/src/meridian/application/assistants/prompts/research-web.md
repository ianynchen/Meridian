---
description: The web access of a research session, one section for each case. Code puts one section in the first prompt.
version: 1
updated: 2026-12-02
hash: 569a378fb48d
---
## open

You can search the web and open pages. Each query and each URL is recorded and shown to
the owner. A `cited` claim needs a page that you opened.

For each question: search, then open the page of the source that owns the fact (the
official documentation first) with the fetch tool (its name ends in `fetch_url`), and
quote that page. A page that you see only in the search results is not opened, and its
text is not a quote. Write `nothing-found` only after you opened the best pages and they
did not hold the answer.

## search

You can search the web, but you cannot open a page. A search result is not a source, so
you cannot write a `cited` claim. Do the local research. Put each fact that needs a page
in `open_questions`, with the URL of the page for the owner. When no fact has a cite,
write one `nothing-found` claim that says what you looked for.

## off

Web access is off for this session. Do the local research only: the sources and the
documents. Do not write a fact that needs the web as a claim: put it in `open_questions`.
If you found nothing in the local research, write one `nothing-found` claim that says
that web access was off.
