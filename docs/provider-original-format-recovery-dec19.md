# Verified original formats and merged federal sources

The source original recovery command previously admitted merged RECAP source
identities only for historical editions or specific existing exceptions. The
public current-edition federal originals can retain a RECAP pathname when their
cluster source is merged with a second source, including scanning-project
provenance. Require the exact native court, PACER case, archive filename,
unambiguous source references and original digest.

A current publisher PDF can also contain a short preamble before its PDF header.
Use the existing complete native PDF page-count validation, exact object digest,
bounded read, source reference guard and guarded original-storage operation.
Preserve all original bytes, including the preamble. Invalid prefixed documents
or ambiguous federal source paths still fail the native original guard.

This is a narrow correction to the isolated original recovery command. No corpus
vector or search implementation changes. The EX131 isolated recovery suite
covers the current merged source identity, a valid current prefixed PDF, an
invalid prefixed PDF, and the existing historical, alias and source guard cases.

## Reuse Review:

- Need: restore exact public provider originals presently rejected by active-edition format and merged-source guards.
- Search: cl/scrapers/management/commands/cl_restore_provider_originals.py, cl/scrapers/test_provider_original_versions.py, installed native source /opt/courtlistener/cl/scrapers/management/commands/cl_scrape_opinions.py and /opt/courtlistener/cl/lib/microservice_utils.py on EX131.
- Native option: existing installed native OpinionScraper archive path and PDF-header checks and cl.lib.microservice_utils native page-count service; existing Django storage and hashlib exact digest checks.
- Gap: current merged RECAP provenance and active PDFs with a verified leading preamble were excluded from the guarded storage branch.
- Decision: extend the existing source predicates and reuse the existing complete-document native validation. No parallel importer.
- Duplication check: the changes remain inside the existing original recovery command and its existing regression suite.

## Root-Cause Review:

- Symptom: the current source original audit refused 23 New Hampshire federal merged-source originals and 11 North Carolina PDFs with leading bytes. All 34 independent archive objects matched the stored expected SHA-1.
- Root cause: the current-edition federal archive check required RECAP as the sole source, while the prefixed-document validation was scoped to historical versions or a specific current publisher format.
- Evidence: the existing provider archive original restoration report, source-format receipts, exact current provider identity records, native guard definitions, and the 19-test isolated EX131 suite.
- Scope: source records with exact original path/digest and proven merged RECAP provenance, and PDFs with a valid native complete-document page count and exact digest. Ambiguous docket aliases, invalid bytes or digest, missing provider identity or incompatible paths fail the native guard.
- Fix strategy: route current merged sources through the source-native strict federal identity check and verified prefixed PDFs through the existing guarded original storage, preserving every byte.
- Regression test: isolated unit test coverage in cl/scrapers/test_provider_original_versions.py test_current_merged_federal_original_uses_exact_source_identity, test_current_prefixed_public_original_uses_native_pdf_validation, test_current_prefixed_original_refuses_invalid_native_pdf and test_merged_federal_source_preserves_versioned_original; all 19 tests passed on EX131.
- Blast radius: public original restoration command only, with no source text, identity, vector, index or promoted watermark mutation. Restore the previous exact source revision if activation verification fails.
