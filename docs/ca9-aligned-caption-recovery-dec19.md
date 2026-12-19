# Ninth Circuit consolidated docket continuation

Native-Code-First Review:

- Need: qualify the full set of appellate dockets stated in the official consolidated decision caption.
- Search: the existing native `cl_scrape_opinions.py` Ninth Circuit URL, publication, caption, and exact companion comparison code, and its existing CA9 regression tests. Checked the installed native controller at `/opt/litigus/source-engine/cl/scrapers/management/commands/cl_scrape_opinions.py`, the actual EX131 container Python site-packages for Juriscraper and its installed standard-library `unittest` runner, and the native PDF text extraction already used by the provider.
- Native option: `ca9_companion_urls` already checks the court heading, filing date, publication stream, cover panel boundary, and appellate docket identity.
- Gap: its docket expression matches only a labeled single-line list. The publisher also places additional numbers on immediately adjacent aligned lines under a plural heading.
- Decision: extend only the existing caption extraction and share its established docket-list expression. Retain all existing identity and edition checks.
- Duplication check: no additional scraper, database path, indexing path, or companion matching implementation is introduced.

Root-Cause Review:

- Symptom: both Ninth Circuit memorandum collectors reject the publisher's December 18, 2026 PDF for 22-1613.
- Root cause: the native source identity invariant requires a docket printed in the appellate caption; its source grammar omits the general aligned continuation class. The exact caption lists 20-73816 after `Nos.` and 22-1613 on the immediately following line at the same text column; native extraction previously recognizes only 20-73816.
- Evidence: the official PDF https://cdn.ca9.uscourts.gov/datastore/memoranda/2026/12/18/22-1613.pdf contains two pages and both numbers at column 53 in its layout text. Current sweep 20261219T005333Z rejects that PDF in both memorandum streams. The corrected current PDF check qualifies both exact publisher URLs.
- Scope: the affected class is plural appellate caption dockets on contiguous, identically aligned lines before the cover panel boundary. Excludes singular labels, nonadjacent or misaligned lines, agency numbers, body citations, unrelated text, and distinct suffixed publication editions.
- Fix strategy: repair the native source grammar by extending the existing native docket loop with an adjacent aligned number-only continuation check and keep all original URL, heading, date, stream, and edition validation.
- Regression test: four new source tests and nine existing Ninth Circuit tests pass on isolated EX131 with the reviewed controller, plus the current official PDF. The larger prior suite has one outdated privacy-hold test failure also reproduced on the unmodified controller. All other 40 tests in the larger corrected run pass.
- Blast radius: changes only the existing Ninth Circuit caption gate. Exact companion body comparison and source edition preservation remain mandatory. A reviewed native source-file rollback restores the prior behavior without changing any watermarks or reclassifying records.

## Catalogue extraction dispatch

Native-Code-First Review:

- Need: extract and index the complete bodies of catalogue opinions using the native asynchronous extraction task.
- Search: existing `queue_opinion_extraction`, its installed worker `extract_opinion_content`, the native Python site-packages `ca9_p` and `ca9_u` source files, the published catalogue subclasses, and the isolated EX131 worker image.
- Native option: native `ca9_p.Site.extract_from_text` and inherited `ca9_u.Site` already implement the extraction logic. Worker and catalogue base modules have identical hashes.
- Gap: the source-list catalogue names do not exist inside the running worker's installed package, although they inherit unchanged native metadata extraction.
- Decision: extend the native task dispatch to pass the corresponding existing worker module for the two catalogue source names. Keep original source identity, metadata extraction and all other worker arguments.
- Duplication check: no new worker, extraction implementation, queue, or indexing path is added.

Root-Cause Review:

- Symptom: the integrated source sweep stored 436 native opinions, of which all 21 newly stored CA9 catalogue opinions had empty bodies despite exact stored PDFs.
- Root cause: the underlying worker module contract is incompatible with the catalogue discovery overlay. Celery imports the catalogue module name but only the installed native base extraction variants are available to the worker.
- Evidence: production Celery logs show `ModuleNotFoundError` for `ca9_catalogue_u`; the installed worker `ca9_p` and `ca9_u` modules are importable and byte-identical to their catalogue base classes. The catalogue classes override only source-list discovery and inherit `extract_from_text`.
- Scope: the affected class is the published and unpublished CA9 catalogue extraction paths, with unrelated ordinary source paths explicitly unchanged.
- Fix strategy: correct the native source-to-worker dispatch contract to map the two catalogue names to their existing inherited native extractors. Requeue only the demonstrated missing bodies through the existing extraction task.
- Regression test: the native isolated worker dispatch regression verifies both catalogue names, the ordinary CA9 name, and an unrelated appellate source. The combined EX131 suite passed 41 of 42, with the sole old privacy-hold assertion reproduced on the unmodified baseline. The exact current official PDF also passes caption verification.
- Blast radius: only the extraction module argument changes for the two catalogue discovery variants. No worker restart, source metadata alteration, provider-watermark advancement, or historical vector generation is required.
