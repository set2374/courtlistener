# Scan-only keyword coverage

Native-Code-First Review:
- Need: native keyword search must index public scanned opinion text after it is loaded and when it later changes.
- Search: inspected cl/search/documents.py, cl/search/models.py, cl/search/signals.py, cl/lib/es_signal_processor.py, and upstream commit 333d9c695111ad193fd0a837ecb9075b72098236. The live native projection and Elasticsearch are empty for four exact stored bodies, and a fifth exact record has no routed document.
- Native option: backport the text projection and update tracking from upstream search commit 333d9c695111ad193fd0a837ecb9075b72098236. Reuse the normal search refresh and vector-preserving incremental indexing command.
- Gap: the deployed pin predates that change, and the Library must preserve existing text precedence and respect already recorded case and docket restrictions. Its docket-only raw SQL lane does not currently queue affected opinion projections.
- Decision: first verify the source-engine backport in the separate public-sourced engine checkout. Gate activation on a co-deployed policy-change refresh and vector-preserving replay. Reuse native decoding, document projection and incremental sync.
- Duplication check: no alternate index, source content store, extraction pipeline, corpus embedding job, or Library projection of native internals.

Root-Cause Review:
- Symptom: text-dependent searches omit scanned bodies already present in the production corpus.
- Root cause: the underlying source mapping invariant is incomplete. The native OpinionDocument, opinion field tracker and change mapping omit xml_scan from the class of eligible body fields. Existing Library direct reads had a separate mapping gap.
- Evidence: production DB and authenticated native API supply complete scan XML. Four existing ES opinions have empty body text; another has no routed ES child. Upstream has the missing field handling.
- Scope: the affected class is structured scan-only opinions from explicitly unblocked clusters and dockets. Preserve existing text streams. Do not add blocked content, change provenance, alter any opinion record, generate vectors, or promote provider state for this repair.
- Fix strategy: add native scan projection after existing source preferences and use native opinion-field live updates. Refresh exact affected rows through the existing native command. Time-bound and verify raw SQL docket and cluster policy changes, ORM policy changes, and operative source withdrawals before activation.
- Regression test: the native unit test in cl/search/tests/test_scanned_opinion_projection.py and public-data harness on EX131 verify exact stored content, non-empty original text, encoding and XML boilerplate, blocked cluster and docket, dated holds, missing parents and preserved projection precedence.
- Blast radius: search projection only. Code and corresponding source reside in the external AGPL engine checkout. Production changes wait for linked policy-refresh proof and the active nightly job to finish.

## Existing-copy refresh

The native task and the docket-only scheduler share one update-only operation in `cl/search/tasks.py`. The generic indexed-document lookup creates its target on a miss, so the scan task uses the opinion document's explicit routed GET and applies a text-only optimistic update. It refreshes already present copies even under a stale route, preserves their vectors and other fields, and never creates a missing child. This constraint also applies when a source-engine ORM save changes a scan field or changes eligibility on a parent record.
