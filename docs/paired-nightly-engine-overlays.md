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
