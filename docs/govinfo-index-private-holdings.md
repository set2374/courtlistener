# Exact GovInfo holdings under index privacy

Native-Code-First Review:
- Need: Account for a verified GovInfo filing already held under index privacy.
- Search: Inspected `cl/scrapers/management/commands/cl_prepare_govinfo_filings.py`, the importer disposition, the model in `cl/search/models.py`, and the Django dependency in `pyproject.toml`. The installed ORM supports related-field selection, so the binder needs no new query library.
- Native option: The existing read-only receipt binder already validates the PDF digests, court mapping, docket family, and opinion version.
- Gap: Its direct match branch conflated a dated index-private opinion with a conflicting edition.
- Decision: Extend that branch with a distinct outcome for one current, text-bearing match with exact URL and digest. Retain the current docket checks and recognize the existing cluster date marker.
- Duplication check: The preflight keeps its existing query and the importer remains the sole authority for writes.

Root-Cause Review:
- Symptom: The December 4 GovInfo preflight reported conflicts for ten authenticated, readable holdings with exact publisher URLs and bytes.
- Root cause: The underlying source is the direct lookup, which used the same undifferentiated blocked flag for an existing holding and for qualification as an import witness.
- Evidence: The archived native output and corpus comparison record matching URLs, SHA-1 digests, dates, current versions and a populated index-privacy date.
- Scope: The affected class is a unique current match on the same eligible docket family and filing date, with exact URL, digest and readable text. Multiple matches, a different edition and a policy hold retain the prior outcomes.
- Fix strategy: Restore the read-only accounting invariant by returning a separate holding status that the same-day witness path ignores.
- Regression test: The EX131 regression test `test_exact_index_private_match_requires_current_public_original` covers exact, conflicting, duplicate and policy cases. `test_index_private_match_cannot_witness_same_day_import` checks same-day staging.
- Blast radius: Native preflight reports only. Rollback restores the previous covered native module. Corpus rows, privacy flags and import permissions stay intact.
