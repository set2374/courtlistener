# Verified Georgia Supreme Court opinion intake

## Reuse Review:

- Need: admit full, version-pinned Georgia Supreme Court releases that the nightly Library collector has qualified.
- Search: inspected `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/scrapers/management/commands/update_from_text.py`, and `cl/scrapers/management/commands/cl_import_verified_oregon_affirmances.py`, plus the verified GovInfo/SCOTUS commands, the December 8 exact batch, and the installed dependencies in pyproject.toml and the source-engine site-packages.
- Native option: use the existing native record builder and writer, the GovInfo/SCOTUS isolated sequence checks, and the Oregon pattern of per-filing reconciliation and receipts.
- Gap: Georgia Commons publishes a text version through an ordered change feed. The old native scrape path cannot fetch the original PDF from its former court address, and the Oregon and GovInfo commands have different identity and edition contracts.
- Decision: wrap the native scraper writer with a thin command for the Library's qualified exact-text packet. The December 8 operational replay establishes the native write boundary and exact repeated-record check.
- Duplication check: the engine receives a staged packet over stdin. It performs no downloads, feed replay, bulk indexing, visibility audit, or cursor changes. It creates records only through the existing scraper writer.

## Root-Cause Review:

- Symptom: the native Georgia run missed 20 releases covering 22 dockets in the December 8 cohort.
- Root cause: the native court catalogue locator stopped working and the court's published crawler rules exclude its document directory. The alternative public source publishes independently addressable exact text versions with their court-origin locators.
- Evidence: the preserved December 8 source pages, exact text digests, docket reconciliation, and 20 successful keyword/Reader receipts establish the recovery path.
- Scope: covers the class of original Georgia Supreme Court published opinion texts across release dates with a printed filing date and full filing docket set. Corrections, withdrawals, public-policy holds, conflicting existing editions, and shared bodies need separate reconciliation. An unreviewed consolidated caption may match an existing exact record; it cannot create one.
- Fix strategy: enforce the source identity and version invariant before any write. Recheck court, date, digest and docket set. Lock overlapping Georgia dockets before reconciliation and use native isolated IDs and the contained transaction for each newly admitted record.
- Regression test: the unit test suite exercises input validation in `cl/scrapers/test_verified_georgia_opinions.py` including held captions, synthetic native replay, re-entry and existing-edition holds on EX131. Compare the December 8 packet to the production exact-digest receipts in read-only mode before enabling scheduling.
- Blast radius: the optional command has no activation side effects. The Library caller must require the exact engine revision and verify native indexing and public Reader before committing the separate feed cursor. Remove activation before removing the engine file. Retain prior batches and receipts for replay.

The command accepts a JSON array on stdin. Each row carries the collector's `dockets`, `filed`, `caption`, `caption_requires_review`, `publisher_url`, `source_id`, `version_id`, `text_url`, `text_sha256`, and the exact decoded `text`. Empty batches are resolved by the Library collector without invoking the command. The default is a read-only preview. `--apply` is for the guarded Library writer. Exit success means the receipts were emitted. The caller must account for every receipt, treat holds as unresolved, and independently verify indexed and API-visible records.

## Verified text storage

Caption and filing date alone cannot identify a published edition. The native caption-derived file path only detects files present in storage, so a missing file can still have a database reference. Georgia had 43 groups of cases with the same caption and filing date in the December 2026 production comparison.

The importer reuses the qualified archive path keyed to the source locator and verified bytes. It retains the native text namespace and the existing Georgia byte limit. The archive reader checks the stored bytes and the native path reservation. Tests cover distinct text editions, a missing but reserved path, and the existing verified PDF callers. No legacy paths are rewritten.
