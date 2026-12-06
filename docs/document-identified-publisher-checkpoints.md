# Document-identified publisher checkpoints

Native-Code-First Review:
- Need: Resume public archives whose catalogue gives a date and URL, and whose originals carry the actual docket.
- Search: Inspected cl/scrapers/management/commands/cl_scrape_opinions.py, cl/scrapers/tasks.py, and cl/lib/microservice_utils.py. The installed native Doctor microservice provides PDF extraction and OCR.
- Native option: Use the existing original checkpoint, OCR queue, exact docket resolver, and scraper ingestion.
- Gap: The checkpoint assumes the docket comes from the catalogue, and the qualified-archive branch rejects index-private opinions.
- Decision: Extend the existing checkpoint for sources that opt into document-derived identifiers.
- Duplication check: The scraper loop, file storage, duplicate detection, and indexing remain native.

Root-Cause Review:
- Symptom: A public trial archive with document-only docket metadata cannot resume a nightly archive crawl.
- Root cause: The underlying checkpoint contract assumes that the publisher lists every docket before the PDF is downloaded.
- Evidence: Carbon County lists trial PDF URLs and catalogue dates, while exact dockets appear inside court-stamped opinions.
- Scope: The affected class is opt-in document-identified archives. Stored originals must match court, allowable date, native source, privacy flags, and digest. Other source paths retain their checkpoint behavior.
- Fix strategy: At the source identity boundary, reuse verified stored originals and resolve a new original's docket before the native importer sees it. Record deferred and ambiguous rows as gaps.
- Regression test: EX131 ran cl/scrapers/test_linked_publisher_originals.py, cl/scrapers/test_qualified_archive.py and cl/scrapers/test_ca9_feed.py. The 33-unit test suite covers privacy, resumed files, bounded backlog, and native OCR.
- Blast radius: The change is restricted to opted-in archives. Restoring the prior native controller rolls back the feature.

## Filing stamps on mixed-text originals

Native-Code-First Review:
- Need: Recover publication-date evidence when the main opinion extracts normally but a marginal filing stamp does not.
- Search: Read the linked intake in `cl/scrapers/management/commands/cl_scrape_opinions.py`, the HTTP client in `cl/lib/microservice_utils.py`, and Doctor's bitonal and extraction views in `doctor/views.py` from its installed EX131 image.
- Native option: Call the existing bounded single-page bitonal converter and return that same raster to the existing OCR endpoint.
- Gap: The normal linked-publisher path retries OCR only when the whole extracted text is empty.
- Decision: Extend the existing linked-publisher qualification to call first-page OCR for a typed date hold after the ordinary identification has checked the docket and court.
- Duplication check: The source adapter checks the stamp identity. The controller retains the same download, duplicate checks, original bytes, storage and extraction queue.

Root-Cause Review:
- Symptom: Native linked-publisher intake holds some Wayne County orders even when the publisher original bears a readable dated clerk stamp.
- Root cause: The source layout puts the stamp on a rotated margin. `cl/scrapers/management/commands/cl_scrape_opinions.py` treats nonempty extracted body text as sufficient to skip the OCR retry even when title-page date evidence is fragmented.
- Evidence: The Dec. 6 EX131 replay called both existing Doctor endpoints on archived Michigan originals and recovered docket-bound stamp lines from page one. The adjacent-day control returned the actual different day.
- Scope: The affected class is OCR-enabled linked publishers that opt in to bounded first-page evidence for a typed date hold. Wrong dockets, failed conversion, non-OCR output and extra pages are counterexamples. Other archives keep their existing qualification.
- Fix strategy: Reuse Doctor on one page under a fixed runtime limit and let the same source verifier reconcile the stamp alongside the original native text.
- Regression test: The unit test suite in `cl/scrapers/test_linked_publisher_originals.py` exercises the source opt-in, page-one request, unchanged saved original, wrong docket and multi-page OCR response. A separate EX131 Doctor endpoint replay verifies the public fixtures and nearby-date control.
- Blast radius: Opt-in linked-publisher qualification only. The source-engine deployment and its Doctor endpoints retain their independent release boundaries.

The installed Doctor distinguishes errors tied to an individual PDF from a service failure. Its `doctor/lib/bitonal.py` places the error code in the JSON response. Document conversion failures remain individual publisher holds, while an internal service failure still fails the source run. The linked-publisher tests exercise both classes.
