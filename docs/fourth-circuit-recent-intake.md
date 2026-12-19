# Fourth Circuit recent opinion intake

The scheduled Fourth Circuit job uses the court’s recent opinion list first.
It also runs the existing GovInfo search. A source coverage hold makes the
job incomplete. The job preserves verified admissions from the rest of the
list and leaves existing access restrictions in place.

Native-Code-First Review:

- Need: Bring published and unpublished Fourth Circuit opinions into the nightly corpus as the court releases them, with one stored opinion for verified distribution copies.
- Search: Inspected dispatch and document admission in `cl/scrapers/management/commands/cl_scrape_opinions.py`, consecutive-duplicate checks in `cl/scrapers/DupChecker.py`, and native docket lookup in `cl/recap/mergers.py`. Checked the installed Juriscraper package and its publisher transport, plus `OfficialRecentSite` and `matches_govinfo_edition` in the upstream fork's `juriscraper/opinions/united_states/federal_appellate/ca4.py`.
- Native option: Run the two source adapters through the existing native download, duplicate detection, docket lookup, opinion writer, text extraction, privacy, and indexing path.
- Gap: The native duplicate checker compares binary digests. GovInfo adds page-level filing stamps that change the binary digest while preserving the underlying decision.
- Decision: Extend the existing native command with the official roster before the GovInfo query. Call the scraper's exact stamped-document comparison after identifying the covered docket and decision date.
- Duplication check: The change adds source binding and edition verification. It uses the existing command, transport, database, writer, and indexes for all persistent state.

Root-Cause Review:

- Symptom: The prior nightly Fourth Circuit run missed court releases that GovInfo had not yet listed. It also stopped after held records while a November 30 decision was absent.
- Root cause: The native schedule used GovInfo as its only Fourth Circuit source and applied early duplicate termination. Dual intake needs a document identity check stronger than docket and date equality.
- Evidence: The December 8 court archive contains 170 distinct linked PDFs. Thirteen court and GovInfo comparisons proved identical operative text despite different PDF bytes. The current production command matches the base `linked-archive-verified-checkpoints` blob.
- Scope: The affected class is published and unpublished Fourth Circuit opinions exposed by the court's rolling roster and the current GovInfo result set. This includes consolidated opinions and alternate docket padding. Historical backfills and other circuits are unaffected. A counterexample is a different decision on the same docket and day.
- Fix strategy: Parse the official roster, walk both source lists, and use precise docket, date, status, and full-opinion equivalence for differently stamped mirrors. Continue after holds and preserve established docket privacy and native content extraction.
- Regression test: The unit test in `cl/scrapers/test_ca4_editions.py` exercises both dispatches, exact duplicates, an unseen decision, lead and companion dockets, changed operative text, publication/date mismatches, and blocked or ambiguous witnesses on EX131. The EX131 roster fixture checks each captured publisher PDF against the bounded public corpus snapshot before activation.
- Blast radius: Scope activation to the paired Fourth Circuit scraper and command files. Restore the previous command and scraper pin to roll back. Monitor the recorded source inventory, unresolved edition holds, and API visibility for any new items.

## Court URLs that now serve an amended edition

The court can keep an earlier release on its recent list after its link begins
returning the amended PDF. The edition helper checks the complete printed
caption docket set and the original and amendment dates. It requires a unique
public original from the same court URL family. An older listing can then be
accounted for when the current PDF digest matches a unique, archived, public
successor. A different date, missing original, uncertain access, or competing
successor keeps the existing review outcome.

The source-offer base revision is `11f7b33b5908657048d32b2cbcaec65d094243b6`.
The only installed code change is `cl/scrapers/ca4_editions.py`. The previous
helper has SHA-256
`a5871a0f1669374c5544e165ac4e49154bf4ee015d01def9f15da2cee4993735`
and the updated helper has SHA-256
`926be2b701e3963955376b6a3a3a444f81629a009cbf1ef5ddec786f43859324`.
The runtime continues to use its reviewed scraper package, executable image
and ordinary writer and indexing paths.

Install the replacement at that path only when the active file matches the
previous hash and both the native sweep lock and shared Library writer lock
are available. Keep the previous file as the rollback input and verify the
replacement hash from both the host checkout and the engine container.
Rollback restores the previous file under those same locks. Existing
archives and their reader identities remain available.

The isolated regression replay uses the two official roster headings for
docket 22-1622, the current court PDF and recorded public original and
successor evidence. It verifies a valid amendment, an older alias, a missing
or restricted prior, an incorrect date, ambiguous successors and a conflict
on a companion docket. The deployment's request-based source offer includes
that public fixture and the activation and rollback materials.

Native-Code-First Review:

- Need: Account for a repointed Fourth Circuit link when its exact public amended edition is already stored.
- Search: Reviewed `cl/scrapers/ca4_editions.py`, the native admission command, the actual court roster, native archive records and authenticated reader evidence for both editions. Checked the installed Juriscraper package, its `OfficialRecentSite` parser and the EX131 image dependencies used by the native extraction witness.
- Native option: Reuse the exact native PDF extraction, court and docket checks, stored opinion digests, archive writer and indexing routines.
- Gap: The original-date check stops the older roster entry when its URL begins serving the amended PDF, despite a verified older archive and a verified current successor.
- Decision: Extend the existing Fourth Circuit helper to prove the original and amended dates and their public stored witnesses before accounting for the older listing.
- Duplication check: The unchanged native command continues to own the fetch, admission, archive and index. The helper supplies the existing duplicate decision.

Root-Cause Review:

- Symptom: One historical roster entry causes the nightly Fourth Circuit publication review to fail even though the amendment and original are independently readable.
- Root cause: The existing edition invariant treats a publisher link as a stable version identifier, but the roster preserves the former release URL while the publisher repoints both URLs to current bytes.
- Evidence: The EX131 source-readback log matches both current PDF digests to the stored December 14 edition. The reader results preserve the date, source digest and complete text of the December 10 original.
- Scope: This class is a published amendment with a stable printed docket set, a unique archived public original and, for a historical alias, one exact archived public successor. Withdrawn, restricted, ambiguous and mismatched editions remain held.
- Fix strategy: Enforce the edition-lineage invariant in the covered helper. Bind printed dates and the complete docket set to the original archive before admitting a successor or treating a repointed link as an existing edition.
- Regression test: The isolated EX131 fixture exercises the current court listing, both editions and the counterexamples above through the existing amendment helper.
- Blast radius: The helper changes the Fourth Circuit decision to admit or recognize an edition. The prior exact file is the rollback target. Review output, public reader parity and source completeness provide the checks after the next sweep.

## Distributor copies and exact publisher amendment identity

Native-Code-First Review:

- Need: Account for an older official listing that resolves to its exact stored amendment when the distributor also supplies the decision.
- Search: Reviewed `cl/scrapers/ca4_editions.py`, `cl/scrapers/management/commands/cl_scrape_opinions.py`, and the installed Juriscraper official roster adapter, alongside the native original identity and source queries.
- Native option: Reuse the printed docket and edition dates, unique archived prior, source URL, full original digest, and searchable successor witness.
- Gap: The successor query currently counts same-day GovInfo records as competing direct court editions. The independent source copies can arrive after successful native admission.
- Decision: Extend the existing amendment witness query to keep distributor candidates visible to the new-edition admission guard, and evaluate the existing exact direct-source successor against other direct or unrecognized source candidates.
- Duplication check: This extends the existing decision helper and leaves native publication, citation, indexing, and duplicate handling in place.

Root-Cause Review:

- Symptom: The December 19 native sweep fails the Fourth Circuit's rolling roster on the older Dewberry link after the provider adds two GovInfo records.
- Root cause: The source identity invariant in `cl/scrapers/ca4_editions.py` uses a broad caption-docket and date query that treats independent distributor records as alternative direct publisher successors.
- Evidence: Both court URLs returned identical 355,917-byte PDFs with SHA-1 `5676df7e30809936f657d1fa47706034f0e09787`. A unique stored official amendment has that digest, date, and complete text. The separate GovInfo copies have different distribution digests and conflicting publication metadata.
- Scope: The affected class is published direct-source amendment aliases with printed dates and an exact prior original. A distributor candidate cannot authorize a new direct edition, supply the direct proof, or excuse an ambiguous direct successor. Unrecognized and conflicting direct sources remain subject to the existing hold.
- Fix strategy: Enforce the existing source identity invariant by excluding only caption-bound recognized GovInfo package candidates from the direct successor witness count, preserving their presence in the new-admission check.
- Regression test: The unit test in `cl/scrapers/test_ca4_editions.py` and EX131 public roster replay fixture exercise the exact stored court successor with multiple distributor candidates, distributor-only and conflicting direct candidates, and the previous printed-date and original-identity counterexamples.
- Blast radius: Single native source helper, no data mutation in the proof path. Activate the reviewed source under the existing locks and preserve the prior file for rollback.
