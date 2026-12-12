# Fifth Circuit filing stamps

Native-Code-First Review:
- Need: Verify official appeals that have a dated electronic filing stamp and no second clerk date on the cover.
- Search: The installed upstream library juriscraper.opinions.united_states.federal_appellate.ca5.Site.extract_from_text extracts the lower court only. Inspected cl/scrapers/ca5_editions.py, the native cl_scrape_opinions controller, the CA4 edition tests, and the header heuristics in cl/lib/recap_utils.py. The OCR helper recognizes page furniture without proving docket, date or court identity.
- Native option: Keep matches_case_cover as the single cover check for both stored text and fresh extractions. Reuse the regular docket line, panel boundary and official URL and digest checks.
- Gap: The current matcher requires an English month in the caption even for a complete, unambiguous first-page electronic stamp.
- Decision: Extend the existing date evidence only for a first-page stamp with matching caption, docket and filing date. Leave revised and conflicting editions for review.
- Duplication check: No new scraper, fetch, edition store, document extractor or index writer is involved.

Root-Cause Review:
- Symptom: A byte-identical Fifth Circuit original failed nightly validation despite a matching caption and electronic filing date.
- Root cause: The source validator in cl/scrapers/ca5_editions.py imposes an incorrect invariant. It assumes a second, written-out date is present on every court cover.
- Evidence: The December 11, 2026 original for 26-30039 has a Case, Document, Page and Date Filed header. Its cover has no spelled-out date. A revised November original carries both a new stamp and an earlier clerk date.
- Scope: The affected class consists of official first-page Fifth Circuit filings with numeric dates. A numeric date in body text, a later page, or an unrelated docket cannot establish identity.
- Fix strategy: Enforce the date invariant at the native source validator. Hold a recognized first-page stamp that contradicts the listing, even if a later written date matches. Accept the full electronic header only in conjunction with the independent court and docket caption and no competing edition signal. Keep the existing date path for ordinary and consolidated written-date captions.
- Regression test: Run the cl.scrapers.test_ca5_editions tests on isolated EX131 with positive and conflicting examples and compare the results on recent published and unpublished covers. The verify-ca5-nightly.py regression fixture checks changed and unchanged rosters. The read-only verify.py canary checks original PDFs, including a mismatched docket.
- Blast radius: The change affects the Fifth Circuit original verifier only. Restore the prior module if the comparison detects unrelated changes. No migration or checkpoint edit is needed.
