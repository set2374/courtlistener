# GovInfo publisher PDF storage

Native-Code-First Review:
- Need: Store each verified federal filing at a path that belongs to its exact publisher edition.
- Search: Checked the verified GovInfo importer and the live `make_objects` and `save_qualified_archive_file` paths in the shared scraper.
- Native option: Call the existing qualified archive storage mode, which derives a path from the publisher URL and digest and checks the database reservation before saving.
- Gap: The GovInfo caller uses caption-based naming even though its receipts bind publisher identity and bytes. GovInfo admits larger verified PDFs than the archive default.
- Decision: Use the existing qualified archive mode and pass the existing GovInfo PDF size limit through the matching native scraper revision.
- Duplication check: The native assembler, storage allocator and filing verifier remain the only write path.

Root-Cause Review:
- Symptom: The December 1–9 census found 24 recent GovInfo and provider pairs that each claimed the same media path with different recorded checksums.
- Root cause: The existing GovInfo importer selects caption-based storage. Storage can regard a path as available when provider media has not been materialized, even while a provider Opinion row references the key.
- Evidence: The production media reconciliation proof separates 21 verified pairs and identifies three outstanding holds. Both physical PDF copies were sourced and checked by digest.
- Scope: The affected class is newly created, verified public GovInfo and direct federal filings. Existing dispositions, resume paths, media views, and provider watermarks are outside the change.
- Fix strategy: Select the existing qualified publisher storage mode with the GovInfo size bound before saving the opinion and the cluster.
- Regression test: The unit test in `cl/scrapers/test_govinfo_read_only_receipts.py` verifies the call contract. The shared scraper unit tests exercise path separation, reserved paths, checksum validation, and files above the default ceiling.
- Blast radius: Local media allocation for newly accepted filings. Previous paths and hold behavior are preserved. The Library source verifier accepts the exact tested command fingerprints.
