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
