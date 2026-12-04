# Verified Tenth Circuit order attachments

Native-Code-First Review:
- Need: Store verified orders published as numbered Tenth Circuit attachments without collapsing their filing identities.
- Search: Inspected `cl/scrapers/management/commands/cl_prepare_govinfo_filings.py`, `cl/scrapers/management/commands/cl_import_verified_govinfo.py`, and installed native PACER filename behavior in `cl/lib/recap_utils.py`.
- Native option: Reuse `get_document_filename`, existing GovInfo staging and duplicate checks, row locking, public source safeguards and native opinion saves.
- Gap: The two GovInfo commands currently key only on the main document number, so they cannot conserve a distinct attachment through preflight and application.
- Decision: Extend the native receipt and path validation for a positive attachment number on a qualified Tenth Circuit order.
- Duplication check: The existing commands remain the only preflight and write path. Missing PACER cases still rely on the reviewed exact public docket bind.

Root-Cause Review:
- Symptom: Five public GovInfo originals with signed Tenth Circuit orders fail intake when the official filing number includes an attachment suffix.
- Root cause: The native GovInfo identity contract assumes attachment zero and loses the positive attachment suffix in its duplicate checks and staging filenames.
- Evidence: Archived GovInfo originals tie each of the five signatures to a positive attachment number, court, docket, docket entry and ordered pages.
- Scope: Qualified Tenth Circuit attachment orders using the same public docket class as main filings. Other courts and ambiguous or policy-held parents remain outside this path.
- Fix strategy: Carry the positive suffix across the native identity contract and use the existing attachment number parameter of the PACER path helper. Keep old receipt files and evidence formats for the main document.
- Regression test: The native unit tests in `cl/scrapers/test_govinfo_read_only_receipts.py` exercise distinct main document and attachment receipt and path identities and deny an invalid scope or suffix.
- Blast radius: Existing digest, docket, duplicate and visibility checks stay in force. The change affects the verified GovInfo preflight and writer pair for this court class.
