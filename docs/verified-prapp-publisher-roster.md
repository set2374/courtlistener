# Native-Code-First Review:

- Need: traverse and reconcile every listed Puerto Rico appellate decision even when a newer row is already stored.
- Search: Read cl/scrapers/management/commands/cl_scrape_opinions.py, cl/scrapers/DupChecker.py, cl/scrapers/tests.py, and the upstream monthly Puerto Rico adapter.
- Native option: reuse the existing full-crawl mode, checkpoint query, deduplicator, downloader and ingestion command.
- Gap: Puerto Rico uses the recent-duplicate stop rule. Its official docket catalog includes consolidated dockets and occasional duplicated year suffixes, so a URL-only checkpoint cannot establish all rows.
- Decision: Extend the existing complete-crawl mode and publication checkpoint for the Puerto Rico appellate catalog because ordinary duplicate ordering cannot prove coverage.
- Duplication check: there is no additional scheduler, fetcher, parser, extraction service, storage or index path.

# Root-Cause Review:

- Symptom: the production source discovered 347 rows and stopped after admitting 40. The sweep report did not demonstrate traversal of the other 307 rows.
- Root cause: The native traversal invariant in cl/scrapers/DupChecker.py treats descending dates after a stored duplicate as proof of earlier coverage. That assumption fails for partly indexed monthly rosters with multiple published docket numbers for one signed original.
- Evidence: run 20261203T164011Z logs show the date-based duplicate stop. The production read-only native checkpoint recognizes 341 of 347 exact source rows. Four remaining rows use consolidated dockets and two printed URLs contain a duplicated final year digit.
- Scope: The affected class is the Puerto Rico Court of Appeals monthly catalog and its consolidated decisions. Does not apply to other court sources or authorize new access routes.
- Fix strategy: Repair the row-conservation invariant in cl/scrapers/management/commands/cl_scrape_opinions.py: apply the existing native checkpoint and traverse every listed source row. Resolve evidence-backed consolidated or malformed URLs and fail closed on remaining missing or conflicting originals.
- Regression test: cl/scrapers/test_prapp_checkpoint.py exercises the exact source file on EX131. The regression test module covers native checkpoints, verified consolidated dockets, a missing row followed by a new record, unrelated court/date identities, and access barriers. A read-only replay reconciled all 347 public October entries.
- Blast radius: the branch is limited to one source. The existing writer locks, source-offer procedure, public intake, indexing, and provider watermarks remain in force.

## Deployment

The deployed management command is a composed source overlay. The baseline command used for review has SHA-256 `39034bba148731753eae0813d9d7f09b4b2ead12e9aa84ba1a7b46a74ca3c09a`. The source-engine installation remains separate from the Library. Apply this command only to the matching baseline while holding the native sweep and provider writer locks.

The existing native sweep loads the change on its next management-command invocation. A targeted operator run may use the normal Puerto Rico Court of Appeals source selector and existing traffic controls. Check the source's held, added and extraction counts against the publisher roster. An unreconciled original remains a source failure. The source scope is the monthly catalog visited by the existing native adapter.

Restore the baseline command under both locks if activation fails. Preserve existing corpus records, checkpoints and provider watermarks. The accompanying regression module exercises complete traversal, storage identity and publisher access barriers.

## December 4 provider overlap

Reuse Review:
- Need: Continue verifying the entire published roster once the provider receives a decision the native sweep already imported.
- Search: Reviewed `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/scrapers/DupChecker.py`, `cl/lib/crypto.py`, the full October roster audit, and the installed Django 6.0.5 storage API on EX131.
- Native option: Reuse the existing checkpoint and source lookup. It already groups observations by court, docket, date and publisher URL.
- Gap: The checkpoint interprets every repeated key as a conflict, including copies of one original held under both native and provider IDs.
- Decision: Extend this checkpoint to count a current public original once when both rows reference the same verified file and digest.
- Duplication check: The change creates no persistent detector, writer, parser or alternate crawler.

Root-Cause Review:
- Symptom: The December 4 sweep discovered 347 Puerto Rico appellate rows and stopped at the first provider/native pair, before the original checkpoint could enumerate them.
- Root cause: The checkpoint's uniqueness invariant conflates a storage row's primary key with the publisher's source identity. Native imports and provider deltas allocate different IDs for the same signed file.
- Evidence: 40 pairs from the October roster shared exact court, docket, filing date, local path and freshly checked PDF digest. All other observed keys had one row.
- Scope: The affected class is exact sharing of a verified public file on the Puerto Rico roster. Different paths, digests, identity, visibility and current versions remain conflicting.
- Fix strategy: Reconcile the source identity by counting the verified file once and preferring a copy with extracted text. Use the smallest ID to break ties deterministically.
- Regression test: The unit tests in `cl/scrapers/test_prapp_checkpoint.py` exercise duplicate order independence, readable selection, different paths and digest, supersession, access restrictions, and altered storage bytes.
- Blast radius: Read-only checkpoint selection. No corpus ID, source URL, vector, or provider state is modified. Roll back to the prior scoped overlay under the same locks.
