Reuse Review:
- Need: Preserve two official docket filings of one court order when the same PDF is published separately for each caption docket.
- Search: Inspected cl/scrapers/management/commands/cl_import_verified_govinfo.py, cl/scrapers/management/commands/cl_scrape_opinions.py, the installed Django search models and the direct-court publisher receipt binding.
- Native option: Reuse the existing Florida docket matcher, staged original SHA checks, qualified file allocator, and the installed native archive's sha256 readback.
- Gap: The importer treats all matching PDF bytes on another docket as a conflict, even when both docket identities and the two independent publisher URLs are corroborated by the shared signed caption.
- Decision: Extend the existing conflict classifier only for Florida's distinct direct-court filing URLs when the current archival witness independently proves both caption dockets and exact file bytes.
- Duplication check: No competing writer, search path, archive, or private-data flow is added.

Root-Cause Review:
- Symptom: A South Florida filing remains held even though the publisher separately released the same signed order on both dockets.
- Root cause: The archive identity invariant in the native source conflates another document under the same identity with a verified shared order filed under a different PACER docket.
- Evidence: The staged published filing and the public lead case archive share the same SHA-1 and SHA-256; the signed caption names both Florida dockets with separate PACER identifiers and distinct court document URLs.
- Scope: The affected class is byte-exact, separately published South Florida orders with both exact dockets in the caption. Counterexamples include a reused filing URL, docket restrictions, amended editions, incorrect filer identity, incidental body citations, or a changed archive digest.
- Fix strategy: Bind each filing to a separate official Florida source URL and the Court caption and an exact existing native public PDF witness, then let the native filing writer store the proven second docket's receipt.
- Regression test: cl/scrapers/test_govinfo_read_only_receipts.py has an integration test for a companion filing, idempotent retry, rejected original changes, source and docket identity changes, and an incidental case citation after the order heading.
- Blast radius: The two dockets retain their own archive paths and existing policy flags. Other publisher and same-docket collision guards continue to apply. Rollback restores the previous verified importer and leaves already verified public records intact.
