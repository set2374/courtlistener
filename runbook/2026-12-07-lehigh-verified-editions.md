# Reviewed Lehigh same-day decisions

Native-Code-First Review:

- Need: Preserve two genuinely distinct public decisions on one docket and filing date without weakening the archive hold for duplicates.
- Search: Reviewed the installed native controller and its `cl/scrapers/management/commands/cl_scrape_opinions.py` Michigan same-day receipt and storage validation. Examined exact signatures and candidate originals on EX131.
- Native option: Reuse the existing root-owned receipt loader, complete identity checks, native docket resolution, and observed index privacy.
- Gap: The existing validator dispatches only to Michigan even when a different publisher can establish the same invariants with independently verified documents.
- Decision: Extend dispatch to the exact Lehigh source module with separately validated court and public URL rules.
- Duplication check: No new writer, text extractor, indexer, receipt format, or external scheduler is required.

Root-Cause Review:

- Symptom: The Lehigh run held an order denying a post-trial motion even though the same day's amended verdict is already present as a separate decision.
- Root cause: The native archive invariant requires a verified distinct-edition receipt before resolving the same-day case, and the source-specific gate admitted only Michigan.
- Evidence: EX131 read both court-hosted PDFs, confirmed the two distinct dispositions and their common docket and filing date, and verified the stored sibling bytes and exact native docket. A duplicate consolidation copy remains outside the signed distinct-edition group.
- Scope: The affected class is exact reviewed civil or other public Lehigh originals that meet all existing linked-archive checks, with the native witness, digest and expected posting metadata. Unreviewed, equal or mismatched documents continue to be held.
- Fix strategy: Extend the existing verified receipt code for the exact Lehigh source and preserve native ownership of the docket, storage and privacy.
- Regression test: The unit tests cover the positive stored sibling, changed filing date, docket and bytes, wrong court, missing listing, identical subjects and hashes, and out-of-archive links. Existing Michigan and archive cases are exercised.
- Blast radius: The shared helper reuses the same verification logic. Lehigh's receipt is optional, restricted to its own archive, and reversible by removing the runtime path and restoring the prior reviewed controller.
