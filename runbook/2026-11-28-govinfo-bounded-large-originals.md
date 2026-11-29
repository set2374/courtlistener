# Verify larger public GovInfo originals through native intake

Native-Code-First Review:

- Need: Verify exact public filing originals above the previous eight-million-byte input ceiling.
- Search: Inspected the installed native `cl/scrapers/management/commands/cl_prepare_govinfo_filings.py`, `cl/scrapers/management/commands/cl_import_verified_govinfo.py`, and the existing Library filing proof and batch code.
- Native option: Reuse the native preflight's inherited per-file bound and receipt validation in both commands.
- Gap: A fixed input bound rejected seven exact official PDF originals between 8,317,753 and 35,885,024 bytes before filing identity verification.
- Decision: Extend the existing shared per-file limit to 40,000,000 bytes and retain the six-filing bound and both digests.
- Duplication check: Native preflight and apply retain one size constant. File identity, docket qualification, storage, OCR and indexing still use their existing paths.

Root-Cause Review:

- Symptom: The publisher archive has seven PDF renditions missing filing-proof dispositions.
- Root cause: The underlying size invariant assumed public original PDFs fit within eight million bytes even when larger versions were published at the exact expected URLs.
- Evidence: EX131 publisher HEAD, exact-byte digests and first-page examination show six recognized filing stamps and one unrecognized stamp. The native read-only verification reports four existing PACER document identities and two unresolved docket identities.
- Scope: Published exact-size originals accepted under the existing GovInfo source contract. Mismatched PDF digests, unresolved dockets, unrecognized stamps, oversized files and publisher refusals retain their existing treatment.
- Fix strategy: Increase the shared native source ceiling and preserve strict whole-file validation, binder behavior, and fixed batch cardinality.
- Regression test: EX131 fixture validates six archived originals, a six-file batch at the exact new size limit, and rejection at one byte over the limit.
- Blast radius: Library transport spools the outgoing tar to disk. The native importer remains bounded to six originals. Release activation refreshes the command hash without altering provider watermarks.
