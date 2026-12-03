# Verified Massachusetts Board Word originals

The historical Massachusetts Appellate Tax Board catalogue publishes both Word and PDF originals. The native loader accepts DOC and DOCX only for this source, after matching the complete bytes to their receipt and confirming the format through the existing document service. It stores the publisher's original with the corresponding extension. The common ingestion pipeline extracts and indexes its text.

Install both reviewed command files onto the isolated CourtListener checkout at upstream commit 4a56195ec3d8a56d192217c1ea49694afb7ec990 with the existing native intake overlays. Update the Maryland, Massachusetts and USPTO Board shared-command digests together under the sweep and corpus writer locks. The source selection for the Massachusetts command also changes. Roll back by restoring both files and all corresponding digests under the same locks.

Native-Code-First Review:

- Need: Preserve official Massachusetts appellate tax reports published as DOC or DOCX.
- Search: Checked the native manifest loader, the existing original-document storage path, the existing extraction endpoint and Word support of the deployed image.
- Native option: Reuse the installed format identification, opinion writer, document extraction, indexing and replay contracts.
- Gap: The tax manifest explicitly accepts only PDF bytes despite proven native support for the public Word originals.
- Decision: Permit an explicit, validated original format for Massachusetts. Preserve the original bytes and use the normal native storage and extraction flow.
- Duplication check: No new document engine, reader, storage path or index is introduced.

Root-Cause Review:

- Symptom: Massachusetts historical reports available in the two Word formats cannot enter the corpus.
- Root cause: The common tax manifest uses a PDF extension and signature for every publisher.
- Evidence: Independent publisher captures of a 2018 DOC and a 2019 DOCX agreed with the issuing Board's text, date and docket when extracted by the deployed native image. The same extractor does not currently return text for the sampled RTF.
- Scope: Massachusetts DOC and DOCX admitted with hash-bound publisher identity. PDF, Maryland and USPTO Board controls retain their existing defaults. Unsupported formats remain held.
- Fix strategy: Bind the declared format to the native type check before storage, then validate the persisted extension and exact bytes on replay.
- Regression test: Isolated EX131 rehearsal with real Massachusetts DOC, DOCX and PDF originals, a disguised format, an unsupported format, and the existing Maryland regression.
- Blast radius: The separately deployed native commands and their source pins. Teardown restores the prior commands while retaining ingest checkpoints and original files.
