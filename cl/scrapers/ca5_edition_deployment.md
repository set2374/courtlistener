# Fifth Circuit public original checks

The official Fifth Circuit 30-day opinion and order list is processed with the
native full-crawl mode. Before ingestion, the document must agree with the
issuing court, docket, and listed filing date. Changed bytes at a current
publisher URL are held for review. Run the approved owner-hosted checks on the
candidate and run a read-only probe of real court PDFs before replacing the
two scraper files in the isolated engine directory. Roll back those two files
to the preceding source if the collector cannot import the candidate.

Native-Code-First Review:

- Need: Visit the full publisher roster and qualify the PDF before writing a case.
- Search: Reviewed `cl/scrapers/DupChecker.py`, `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/scrapers/ca4_editions.py`, and the installed site-packages adapter `juriscraper/opinions/united_states/federal_appellate/ca5.py` in the production image.
- Native option: Reuse the CA5 parser, full-crawl controller, original PDF download, extraction service, and existing error and duplicate handlers.
- Gap: Consecutive duplicates can interrupt the roster. A publisher link and filing stamp can disagree with the docket and date printed on the body.
- Decision: Configure full traversal for the CA5 module and extend document admission with a Fifth Circuit body check.
- Duplication check: The existing parser and writer still own roster processing, deduplication, storage, and indexing.

Root-Cause Review:

- Symptom: The nightly Fifth Circuit roster left decisions missing behind duplicate rows and served another opinion under Reed.
- Root cause: The underlying source invariant failed in `cl/scrapers/DupChecker.py`: a five-duplicate exit assumes duplicates prove an older part of a roster was complete. Separately, the PDF identity invariant failed when a signed header and publisher listing disagreed with the body.
- Evidence: The retained 214-row court listing, comparisons of official PDFs against stored corpus hashes, and the native controller duplicate replay. The baseline reached 16 rows.
- Scope: The affected class is all Fifth Circuit official roster opinions and orders, including consolidated dockets. Counterexamples include other courts, duplicate source URLs whose current digest is already verified, and candidate PDFs with another docket printed in their caption.
- Fix strategy: Enforce the completeness invariant at the source adapter with the existing full-crawl controller in `cl/scrapers/management/commands/cl_scrape_opinions.py`. Enforce the issuing docket and date invariants at the original-byte admission point before deduplication or any DB write.
- Regression test: The EX131 `nightly-ca5-guard/verify-ca5-nightly.py` test fixture runs six cases over changed and unchanged 214-row rosters, the 14 missing decision witnesses, valid consolidated dockets, malformed dockets, changed bytes, and the wrong Reed PDF. The production read-only `verify.py` canary checks three court PDFs and rejects the misbound original.
- Blast radius: One court-source module. The controller reports an ambiguous document as a source gap while processing the other rows. Rollback restores the preceding scraper without touching corpus or watermark state.
