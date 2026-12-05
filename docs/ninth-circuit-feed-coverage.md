# Ninth Circuit decision feed coverage

Native-Code-First Review:
- Need: Visit every item in the Ninth Circuit opinion and memorandum feeds, even when the provider and court publish overlapping decisions.
- Search: Checked the installed juriscraper/opinions/united_states/federal_appellate/ca9_p.py and ca9_u.py and inspected cl/scrapers/DupChecker.py, cl/scrapers/management/commands/cl_scrape_opinions.py, and cl/lib/microservice_utils.py.
- Native option: The existing controller supports exhaustive traversal while retaining its content-hash duplicate check and native extraction and indexing.
- Gap: The two 25-row feeds use early stopping. Alternate docket links can also expose the same opinion in PDFs with distinct byte hashes.
- Decision: Reuse the existing exhaustive mode for the two bounded sources. Bind differing bytes to the court, cover dockets, publication status and exact decision body before treating them as represented.
- Duplication check: Continue to use the two native sites, native PDF retrieval, Doctor and the native opinion writer. No secondary corpus or writer.

Root-Cause Review:
- Symptom: Three otherwise available Ninth Circuit memoranda were missing from search after the native source reported success.
- Root cause: An unchanged listing hash or the next duplicate/date threshold can end a feed before all listed decisions are processed. Listing overlap with another ingestion source makes that assumption false.
- Evidence: The December 5 feed stopped after five duplicate documents and left docket 25-3954 unprocessed. A later publisher comparison found additional missing records and alternate PDFs with different byte hashes on consolidated opinions.
- Scope: The affected class is the Ninth Circuit's official opinion and memorandum feeds. Companion dockets must be on the signed cover, on the same filing day and in the same publication stream. Counsel-only differences may accompany identical decision text. A materially different opinion or an unverified cover needs individual review.
- Fix strategy: Repair the controller invariant that every source row is visited by traversing both feeds end to end, keep the native exact-hash screen, and compare verified companion candidate text before a new native record is created. Keep specific unresolved editions visible in the native failure evidence.
- Regression test: The unit tests in cl/scrapers/test_ca9_feed.py exercise the duplicate cutoff with a later unfamiliar document, pending companions, exact decision text, counsel-only changes and materially different text.
- Blast radius: The two existing bounded feeds and their official CDN PDFs. Revert the pinned controller for rollback. It has no provider checkpoint or historical vector generation responsibility.
