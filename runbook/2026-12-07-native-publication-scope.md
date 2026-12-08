# Explicit native publication scope

Native-Code-First Review:
- Need: Carry an adapter's explicit publication limit into the nightly evidence that the Library already consumes.
- Search: Reviewed `cl/scrapers/management/commands/cl_scrape_opinions.py`, the installed Juriscraper adapter contract and the Library census consumer.
- Native option: Extend the existing native source-identity export and keep using it for every source.
- Gap: The existing export provides an identity and status but cannot identify a source whose public results are keyword-filtered.
- Decision: Extend the existing scraper identity dictionary with the adapter's publication scope when declared.
- Duplication check: No second identity file, reporter, data writer, or coverage computation is added.

Root-Cause Review:
- Symptom: Successful collection from the Lehigh keyword search could be credited as full case coverage.
- Root cause: The native inventory source invariant distinguishes run success but previously discarded the scope of an explicitly bounded publication surface.
- Evidence: The court returns results for required keywords and offers no all-records listing in its public form. The Library census uses the controller's source inventory and successful run receipts.
- Scope: Any native source class explicitly declaring a publication scope. Unannotated existing sources retain the existing payload.
- Fix strategy: Export the scope in the existing source inventory, and consume it as an explicit source limitation in the Library census.
- Regression test: The unit test in `cl/scrapers/test_native_publication_scope.py` compares exact inventory output for declared and legacy sources.
- Blast radius: The source identity JSON receives one optional field. Pair controller activation with the compatible Library census and retain the prior command pin for rollback.
