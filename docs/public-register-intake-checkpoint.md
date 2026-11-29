# Resuming a published decision register

Native-Code-First Review:
- Need: resume a full court register after partial ingestion and observe newly released decisions at any point in the catalog.
- Search: reviewed cl_scrape_opinions.py, DupChecker.py, scrapers/utils.py, extract_opinion_content in scrapers/tasks.py, search/models.py and the production native owner unit. Checked the installed Django ORM functions and the deployed IncrementingLocalFileSystemStorage implementation in the native container.
- Native option: reuse existing Opinion download URL and stored-original metadata, native hash checking, native extraction tasks and normal native object creation. Opinion.download_url already has an index.
- Gap: the standard hash check runs after fetching every PDF and may stop on early duplicates. A full crawl preserves enumeration but does not checkpoint downloaded originals or resume an interrupted extract.
- Decision: extend cl_scrape_opinions.py at the existing per-document apply loop for explicitly opted-in single-PDF publishers. Reuse the live opinion row as the checkpoint.
- Duplication check: one native apply and extraction path remains. The same lock and native opinion data serve historic backfill and subsequent nightly passes.

Root-Cause Review:
- Symptom: at least 5,403 single-justice originals need initial intake. A failed run may have accepted many originals, but the current native command would request them again on restart and an ordinary duplicate threshold may omit releases in older pages.
- Root cause: the underlying source identity invariant is enforced only after download. The native duplicate mechanism records a digest after fetching content and applies a newest-first duplicate heuristic. The public archive enumerates durable document URLs and can contain newly cataloged entries with older decision dates.
- Evidence: native DupChecker.py and cl_scrape_opinions.py behavior, indexed Opinion.download_url field, and the EX131 full-catalog replay with 55 pages.
- Scope: the affected class is opt-in court archives that publish one identified PDF per result, with a preserved original and court, docket and date metadata. Other native scrapers and provider deltas are unaffected.
- Fix strategy: enforce the source identity invariant before retrieval. Reuse native original identity before downloading, requeue an incomplete extraction from its native file, and fail closed when a publisher URL changes court, docket, date or original digest during a full audit. Keep full register observation.
- Regression test: EX131 fixture tests verify resumption, interruption recovery, remaining late decisions, malformed/changed identities, distinct URLs and behavior on sources without the opt-in.
- Blast radius: separate source-level opt-in, no additional corpus, schema or provider checkpoint. Restore the prior source and adapter together to roll back.

EX131 verified six scenarios against the production command methods with an isolated model and extraction queue. Existing original files and decision identifiers were checked on resume. A native full crawl can recheck stored body digests.

The first production canary reached the installed Django query iterator, which opened its values-list cursor before crossing into a synchronous thread. The whole bounded checkpoint lookup now runs through the same sync bridge used by native scraper mutations. An isolated EX131 SQLite fixture reproduced the installed iterator failure and exercised the new path through the exact native command, including the join on court, docket and decision date.
