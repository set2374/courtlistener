# Seventh Circuit combined opinions

The court feed can publish the prevailing opinion and a separate opinion as
separate author entries for the same PDF. The court's response embeds the
author in a metadata line immediately before the PDF. Compare the full PDF
when both entries identify the same court document. Keep the source response,
hash, opinion, cluster, and index that the existing intake path has stored.

## Native-Code-First Review:

- Need: Recognize one combined court document behind multiple author entries.
- Search: Reviewed `cl/scrapers/DupChecker.py`, `cl/scrapers/management/commands/cl_scrape_opinions.py`, the installed `site-packages/juriscraper/opinions/united_states/federal_appellate/ca7.py`, and the deployed companion scraper's envelope checks.
- Native option: Reuse the opinion collector, its hash duplicate check, the native opinion model and original-file storage, and the existing duplicate exception.
- Gap: The published-opinion collector hashes the whole response, so different author metadata can produce different hashes for one PDF.
- Decision: Extend the collector after exact-hash checking. Compare PDF bytes only for current Seventh Circuit originals with the same verified court document identity.
- Duplication check: The existing collector still owns download, storage, deduplication control, and indexing. There is no parallel fetcher or writer.

## Root-Cause Review:

- Symptom: The court can list the same complete opinion PDF twice and expose different response hashes for each entry.
- Root cause: The document identity invariant in `cl/scrapers/DupChecker.py` assumes source response bytes identify one opinion. The issuing court changes the response envelope for author-role links to the same PDF.
- Evidence: The current court feed and two separately captured original responses have distinct author metadata and identical PDF bytes. A previously ingested opinion confirms that native storage includes the envelope.
- Scope: Published Seventh Circuit opinion links only, with the same docket, date, document number, sequence, and complete PDF. Other sources, document locators, mismatched envelopes, and changed PDFs take the existing path.
- Fix strategy: Verify the source envelope against its link and compare the PDF with the hash-verified original in native storage before admitting a new opinion.
- Regression test: The EX131 `ca7-duplicate-guard/verify-ca7.py` fixture runs five cases covering the published feed pair, alias and plain-PDF storage, changed editions and locators, and the native collector's duplicate control.
- Blast radius: The published Seventh Circuit collector reads matching current originals. Rollback restores the preceding collector and leaves corpus, indexes, and checkpoints intact.
