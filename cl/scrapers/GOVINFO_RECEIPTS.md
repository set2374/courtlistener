# Read-only GovInfo companion receipts

Native-Code-First Review:
- Need: Reuse a verified existing same-day filing as evidence for a pending published filing.
- Search: Inspected cl/scrapers/management/commands/cl_prepare_govinfo_filings.py and cl/scrapers/management/commands/cl_import_verified_govinfo.py alongside the existing staged intake ledger. Verified installed native command hashes on EX131 and checked the installed Django container for PDF library dependencies.
- Native option: The native case-day resolver, transactional importer, and existing writer locks establish docket identity and disposition.
- Gap: The latest publisher PDF may have a new digest even when the existing official filing remains readable and unchanged.
- Decision: Extend the native resolver to return its docket receipt for unresolved same-day holdings and allow an exact read-only companion ID checked by the existing importer.
- Duplication check: The original resolver, parser, importer, and search indexing remain the only execution paths.

Root-Cause Review:
- Symptom: Five current Pennsylvania federal decisions were stranded behind four previously verified opinions on their docket dates.
- Root cause: The same-day source revision invariant meant the intake could use only current archive files as proof of an original held filing. The publisher had reserialized four identical filings.
- Evidence: Production readback paed-native-witness-proof.cNm5je5Q/readback-proof.sha256 establishes the four held originals and five distinct published orders.
- Scope: Public official companion receipts for the same court, PACER case, docket, and file date. Protected, missing, or mismatched holding identities stay held.
- Fix strategy: Enforce the native identity invariant by constraining each historical receipt to an already held opinion and fail its case-day closed if native disposition no longer confirms the exact holding.
- Regression test: The unit test cl/scrapers/test_govinfo_read_only_receipts.py covers exact, missing, mismatched, and policy-held companions on EX131.
- Blast radius: A failed historical identity holds its docket-day. Regular batches maintain the old wire representation, and a legacy importer is rejected before sending a new read-only batch.
