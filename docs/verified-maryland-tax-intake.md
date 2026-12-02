# Verified Maryland Tax Court intake

This management command applies an operator-staged Maryland Tax Court batch through the native `OpinionSiteLinear` and `cl_scrape_opinions` workflow. The source collection and review remain outside the engine. The command accepts an exact archived PDF or a page segment verified against an archived original. It validates the public source URL and both content digests before writing. The native court and courthouse must already exist.

Run `python manage.py cl_import_verified_maryland_tax --batch <batch.json> --skip-checks` for read-only preflight. The authorized writer invokes the same command with `--apply` while holding the corpus writer lock. The source-engine process receives public PDFs and a batch manifest only.

Native-Code-First Review:
- Need: Apply already qualified Maryland Tax Court decisions through a command whose production source and exact inputs can be pinned and reviewed.
- Search: Checked `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/scrapers/management/commands/cl_import_verified_ohio_orders.py`, and installed Juriscraper `site-packages/juriscraper/OpinionSiteLinear.py` and `site-packages/juriscraper/AbstractSite.py` for staged-file support and checkpoint binding.
- Native option: Extend `OpinionSiteLinear` for staged public originals and invoke the native `scrape_court` and published-original checkpoint.
- Gap: The upstream site list does not contain a Maryland Tax Court adapter and the Ohio command uses a different court identity and disposition contract.
- Decision: Wrap the existing native scraper with bounded manifest and content validation. Reuse the existing sequence check and database and storage models.
- Duplication check: The native scraper and extractor continue to own database writes, original storage, queueing, privacy, and indexing.

Root-Cause Review:
- Symptom: The Maryland Tax Court archive could be loaded only with manually staged operations, and the normal native sweep could not apply its verified records.
- Root cause: The source archive omits docket metadata or combines separately signed decisions in a single PDF. Native URL checkpoints require a resolved filing identity and a distinct URL per decision before they write to the corpus.
- Evidence: The EX131 `application.jsonl` proof covers 23 qualified decisions and 22 dockets, including the two Robertson dates on a shared docket and the four independently addressed page segments.
- Scope: The affected class is exact public Maryland Tax Court decisions with reviewed or corroborated captions, docket numbers, signed dates, URLs, and PDF digests. Changed original identities and conflicting stored docket or privacy state stay held.
- Fix strategy: Enforce the source identity contract before native intake. Preserve page anchors, retain the index-private flags, and pass verified inputs to the existing native checkpoint, storage, and extraction path.
- Regression test: The isolated EX131 harness runs read-only preflight, apply, extraction, indexing, exact replay, and an existing-identity conflict test against staged official originals.
- Blast radius: Applies only under the existing corpus lock to the registered Maryland Tax Court. Disable the host settings before removing the installed command. Retain source evidence and existing records for recovery.
