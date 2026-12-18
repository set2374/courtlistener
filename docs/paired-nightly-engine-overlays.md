# Paired nightly engine overlays

The CourtListener source in this revision is available under the GNU Affero General Public License, version 3 or later. The deployment base is `4a56195ec3d8a56d192217c1ea49694afb7ec990` in the public engine fork. This revision supplies an incremental overlay for that deployment. The overlay manifest lists each supplied file and its SHA-256. Existing independent engine overlays and their source offers remain part of the distribution.

The overlay provides native management commands for exact archived opinion originals, JPML archive intake, and incremental search documents. It includes the corresponding scraper, document and extraction helpers. The Fourth Circuit amendment helper is the same file published at `108bb3b024f347a0cf9968f7701a0ba39456eca3`.

## Deployment and reversal

Use the upstream build and Compose configuration from the deployment base. The commands run through the same Django environment as `manage.py`, with its configured PostgreSQL, file storage and worker services. The original recovery command accepts JSON arrays on standard input and uses `LITIGUS_PROVIDER_STORAGE_BUCKET` for unsigned reads of public publisher objects. An entry in verification mode never requests a source object. Provider and database credentials use the deployment's existing external configuration.

After acquiring both existing writer locks, verify the active file hashes against the reviewed preimages, stage the eight changes as one overlay and save the previous bytes. Verify the new files from the checkout and inside each engine process environment that uses them. Keep the existing input, database, media and index mounts. Roll back the eight files as a set under the same locks, removing the newly installed files that were absent from the preimage. The deployment's existing independent scraper and engine source notices still apply.

## Reuse and root cause

Native-Code-First Review:

- Need: Repair missing opinion originals by the exact stored public identity and apply separately reviewed archive and index corrections.
- Search: Reviewed the existing commands under `cl/scrapers/management/commands/`, the native archive writer and PDF identity guards in `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/scrapers/tasks.py`, and the existing search-document update command.
- Native option: Use the engine's opinion model, provider transport, storage guard, existing document extraction and index commands.
- Gap: When opinion text arrives independently of an original PDF, the ordinary apply path can leave the original unavailable. Older unresolved IDs and federal archive objects require another call to the existing guarded storage path.
- Decision: Reuse the exact reviewed native overlay and call the existing guard. The management command verifies paths and digests and delegates public file writes to the native guard.
- Duplication check: The overlay uses the existing engine models, media store, source transport and indexing hooks. It introduces no independent store.

Root-Cause Review:

- Symptom: The indexed opinion and its original file can disagree in availability when the provider supplies usable text and a reference to an unavailable or uncollected original.
- Root cause: The incremental publication path can complete after indexing the supplied text, while source PDFs are obtained separately. Retrying requires checking the current opinion reference and exact digest. Federal archive paths also require checking the owning docket and any existing docket-document owner.
- Evidence: The paired package binds all eight engine hashes. The isolated restoration fixture exercises the exact covered command, controller, and provider-opinion selection query against a fixture PostgreSQL database.
- Scope: The affected class is current public opinion identities with ordinary or federal archive originals. This is bounded to exact applied references and an individually verified storage path. Counterexamples are a different PDF at the same path, a restricted docket family, and an archive path already owned by a docket document. The rule preserves dated crawler policy and also supports verification of an already-stored PDF.
- Fix strategy: Reuse native archive validation and atomically write the verified publisher bytes to their recorded path. Preserve source, opinion, docket and index metadata.
- Regression test: The EX131 isolated PostgreSQL fixture rehearse-exact-paired-native-restoration.py exercises the paired command and controller. Regression cases cover restoration, rerun of present files, verification without source reads, a path owned by a docket document, restricted docket families, changed digests and unsupported paths.
- Blast radius: The eight engine files listed in the paired manifest define the overlay. Retain the validated preimages and apply or reverse the set while the existing writers are serialized.

## Connecticut Board companion checkpoint

The existing publisher-original checkpoint also supports reviewed archive PDF listings backed by a previously stored HTML edition. The native scraper supplies a protected receipt with the exact revisioned publisher PDF URL, reviewed HTML URL, docket, decision date, stored HTML digests and publisher PDF digest. The controller checks the saved original, identity and existing access state and audits the PDF digest on publisher rechecks. An absent or mismatched witness follows the normal original verification path.

The targeted native scraper and controller tests passed on isolated EX131. A separately read-only production checkpoint reconciled 113 of 113 reviewed archive entries, including all 113 publisher audit digests, with zero holds.

Native-Code-First Review:

- Need: Recognize reviewed Board PDF listings backed by a previously stored HTML edition.
- Search: Native `published_original_checkpoint`, `stored_archive_digest_matches`, and current Board companion support in `cl_scrape_opinions.py`, plus the installed native scraper package and deployed engine modules on EX131.
- Native option: The existing publisher checkpoint verifies the stored original, dated docket identity, access state and reviewed digests.
- Gap: The archive source was excluded from the current Board's existing companion mechanism.
- Decision: Extend that source eligibility under the same native checkpoint and publisher audit digest contract.
- Duplication check: No additional database, original store, network transport or indexer exists in this change.

Root-Cause Review:

- Symptom: The national sweep repeatedly treats archive listings as missing although the reviewed decision is already available through the Library reader.
- Root cause: The source identity invariant in the archive scraper and controller lacks the inverse reviewed companion identity mapping from revisioned PDF listings to stored HTML originals.
- Evidence: 113 exact source and stored digests, dated docket matches, bidirectional source text comparison and authenticated reader readbacks. The read-only candidate checkpoint verified all 113 entries with zero holds.
- Scope: The affected class is reviewed Connecticut Board archive PDF and HTML companion pairs. Wrong source, date, original digest, docket or access metadata still fails the native guard.
- Fix strategy: Repair the publisher source identity invariant by reusing the existing reviewed companion callback and preserve the publisher recheck digest for the revisioned original.
- Regression test: Isolated EX131 native scraper test suite (23 tests) and two controller unit tests including mismatched identity and access counterexamples. Read-only production verification of every reviewed pair.
- Blast radius: The native archive checkpoint and its optional protected receipt. Reverse the paired controller/scraper revision under the existing writer lock if the next sweep fails; no stored opinions need to be removed.
