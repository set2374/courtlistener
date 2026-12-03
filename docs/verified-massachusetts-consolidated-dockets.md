# Verified Massachusetts consolidated reports

The Massachusetts Appellate Tax Board loader accepts the complete, source-verified docket field up to 640 characters. The default for other native tax sources remains 200 characters. The fields stay printable and the command verifies the issuing court, publisher URL, reported date and the original file hashes before any write.

Install both changed commands under the CourtListener checkout rooted at upstream commit 4a56195ec3d8a56d192217c1ea49694afb7ec990, with the existing verified opinion ingestion overlays. Use the file digests at this revision to select the Massachusetts command and the shared Maryland command in the calling process. The Maryland Tax Court and USPTO Board intake paths also pin the shared command. Activate all matching file selections under the sweep and corpus writer locks. For rollback, restore both command files and the previous selections together.

The native command stores one report for each qualified original with its complete docket string. Links to an identical original retain their publisher evidence and must resolve through the same report identity. The normal native writer, stored-original verification, indexing and replay checks apply.

Native-Code-First Review:

- Need: Preserve the complete docket lists on historical reports of the Massachusetts Appellate Tax Board.
- Search: Inspected the native tax manifest, the default shared-source contract, the native Docket TextField, the indexed docket representation and the established isolated native rehearsal.
- Native option: The existing native ingestion command stores and indexes the complete docket string and rechecks it on replay.
- Gap: A fixed 200-character guard rejects official originals listing 27, 36 and 64 dockets before that native path can run.
- Decision: Set a bounded 640-character docket field specifically for this source through the existing source configuration.
- Duplication check: The same manifest loader, native writer, opinion extraction, search index and exact replay path own all behavior.

Root-Cause Review:

- Symptom: Three original Massachusetts Appellate Tax Board reports could not enter the corpus with their full docket lists.
- Root cause: The shared importer rejected all docket strings over 200 characters even though consolidated report identities can exceed that number and the native storage uses a text field.
- Evidence: The Board's signed originals list 27, 36 and 64 dockets. The first two lists appear in the covers, and the 64-docket list appears in Appendix A. The old loader raises an identity error on the qualifying input.
- Scope: The Massachusetts Board source only. Source verification and the other native tax sources retain their existing settings.
- Fix strategy: Preserve the exact complete docket supported by the original when it fits the source-specific bound. Keep the original digest, index-private policy, authoritatively proven date and exact publisher identity.
- Regression test: Rehearse the three matched originals, an ordinary Massachusetts original, the shared Maryland intake, and over-limit or invalid records in isolated owned services. Verify stored docket strings, indexed fields, original hashes and idempotent replay.
- Blast radius: A limited source configuration with one shared validator. Restore the former command pair and their corresponding source pins for rollback.
