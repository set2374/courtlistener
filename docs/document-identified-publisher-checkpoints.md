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
