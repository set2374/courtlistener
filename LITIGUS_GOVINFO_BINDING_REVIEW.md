
## Verified same-day federal filing companions

Native-Code-First Review:
- Need: qualify public federal filings with an exact same-day official companion where the single-filing assessment cannot distinguish multiple opinions.
- Search: checked the native `cl_prepare_govinfo_filings.py` and `cl_import_verified_govinfo.py` commands, the existing `disposition` and `apply_batch` paths, and the established Library staging, proof-cache and replay code.
- Native option: reuse the native importer's existing `disposition` and verified-batch interface, with independently verified publisher proof from the existing bounded manifest.
- Gap: the current single-filing preflight discards evidence of the known official companion before staging, even though the native command can identify both filings in the same ordered batch.
- Decision: extend the existing preflight report and batch stager to pass the exact companion proof first and keep the native corpus write path responsible for authorization and deduplication.
- Duplication check: this extends the existing native command and resumable intake queue. It creates no new scraper, database store or filing importer.

Root-Cause Review:
- Symptom: a published recommendation can remain absent from the corpus when the same case and day already contain its exact published acceptance order.
- Root cause: the native read-only preflight assesses each filing independently and cannot apply the same known-opinion invariant the native importer uses within an ordered batch.
- Evidence: an isolated PostgreSQL integration test ran the actual native preflight on nineteen public synthetic filings. Only the distinct exact companion resolved the same-day hold. The production recovery verified six candidate recommendations and six previously stored orders through the normal API and citation evidence checks.
- Scope: this class requires a unique public docket, distinct verified documents, one filing date, and an exact official companion from the same sealed window. Counterexamples include a wrong docket or date, unsupported extra holdings, restricted dockets, corrupt bytes, stale publisher proof, and an oversized batch.
- Fix strategy: carry the native source identity invariant through preflight and stage the exact independently validated companion before the candidate, then reuse the existing native apply and verification commands.
- Regression test: the EX131 native integration test covers exact pairing, the wrong date, extra holdings, corrupt bytes and access holds. Library tests cover companion order, fresh-revision restaging, retry, verified byte loss, wrong case and packing bounds.
- Blast radius: existing federal filing preflight and intake on the separate published source branch. Retain the prior vetted command for rollback under the corpus lock. The same public source and API verification gates apply.
