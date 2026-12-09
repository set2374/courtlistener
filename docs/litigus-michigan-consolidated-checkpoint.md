# Michigan consolidated opinion checkpoints

Native-Code-First Review:
- Need: Recognize an archived consolidated Michigan opinion when the publisher's list shows only its lead docket.
- Search: Reviewed the Michigan catalogue site, its identify_original and docket_keys helpers, and the native published_original_checkpoint implementation.
- Native option: Reuse the Michigan original identity verifier and the existing archive digest and privacy checks.
- Gap: The fast docket comparison cannot recover the full docket set from a lead-only listing.
- Decision: Invoke the same publisher identity verifier with the stored caption only after an otherwise valid multi-docket archive fails the fast comparison.
- Duplication check: Original qualification owns docket extraction and the native checkpoint owns archive verification.

Root-Cause Review:
- Symptom: Successfully filed and searchable Livingston order 2147444210 was held by the archive checkpoint.
- Root cause: The catalogue lists 18-29723-CB while the signed caption explicitly consolidates 18-29729-CB. Intake stored the full set. The metadata-only checkpoint required equality with the lead docket.
- Evidence: Signed publisher original and native archive match SHA-256 7a3da76da001d442b7b625cf65d023db990b81780e8376d2db9272cd21ce8ed6. Both dockets are in its first-page caption.
- Scope: Michigan Business Court originals with exact archive bytes, ordinary public-record safeguards, and more than one stored docket. A mismatched docket, date, venue or proposed order stays held.
- Fix strategy: Keep the existing fast comparison and verify a rejected multi-docket archive against the same publisher-specific identity rules that admitted it.
- Regression test: Run the native checkpoint test for explicit consolidation, unrelated dockets and a proposed order on EX131. Replay the original and the full saved catalogue.
- Blast radius: Adds one bounded text lookup when the Michigan fast comparison fails on an otherwise qualified multi-docket record. Restore the prior command and pinned scraper path to roll back.
