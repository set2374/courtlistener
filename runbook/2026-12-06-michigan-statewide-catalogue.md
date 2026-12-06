# Michigan Business Court statewide sweep

Native-Code-First Review:
- Need: Schedule the public statewide Business Court catalogue once, route each original to its real trial court, and report coverage through the existing sweep and census.
- Search: Read `cl/scrapers/management/commands/cl_scrape_opinions.py` at handle, build_source_inventory, scrape_court and published_original_checkpoint. Checked `juriscraper/opinions/united_states/state/michigan_business_catalogue.py` and the Library's `scripts/run_native_opinion_sweep.sh` log consumer.
- Native option: Reuse the command's scheduling, per-court original checkpoint, PDF extractor, docket and opinion writer, and coverage log markers.
- Gap: The current command treats each module as one database court. Michigan offers one statewide catalogue with numbered circuit identities.
- Decision: Extend the native command at the publisher routing boundary with one collector under the existing aggregate registry ID. Reuse the native writer and coverage evidence for each existing circuit registry record.
- Duplication check: Reuse the native scheduler, writer, archive and checkpoints. Public-source parsing remains in the source adapter.

Root-Cause Review:
- Symptom: Michigan circuit Business Court decisions are available through the statewide catalogue and the native nightly job lacks this channel.
- Root cause: One module currently resolves one docket court, while the source catalogue covers many independently identified courts.
- Evidence: The official roster has 4,620 rows, with 4,606 assigned to 16 populated circuits and 14 holds. The existing monitor matches the started source, result and failure IDs. The aggregate and numbered circuit identities exist in both registries.
- Scope: The affected class covers every numbered circuit represented by the statewide Business Court catalogue, including zero-row, disabled, or held circuits. Excludes unrelated source modules, unpublished decisions outside the catalogue, and alternate document editions lacking identity evidence.
- Fix strategy: Repair the source-to-court routing contract by separating the statewide publisher locator from the docket court identity. Inventory the collector and circuit IDs, partition one validated publisher snapshot without dropping rows, and dispatch only through the corresponding enabled native court checkpoint.
- Regression test: `cl/scrapers/test_michigan_catalogue_dispatch.py` checks single collection, per-circuit dispatch, disabled and unassigned inventory, stop-on-denial and coverage log identity. The EX131 replay covers the 4,620-row official snapshot and existing linked archive regression tests.
- Blast radius: The special dispatch runs only when the paired source is registered and enabled. Activation also requires the deployed circuit registry flags and a scheduled sweep receipt. The existing cautious same-day edition behavior remains in force.

## Native checkpoint identity

Native-Code-First Review:
- Need: Reuse court-stored files only with the correct publisher identity and find stale or differently spelled dockets before writing.
- Search: Read `cl/scrapers/management/commands/cl_scrape_opinions.py` at original checkpoint and docket resolution and the sibling `juriscraper/opinions/united_states/state/michigan_business_catalogue.py` at source binding.
- Native option: Keep the current digest, public-access, same-day edition, and court-scoped docket guards. Use the installed Django ORM Q filter and its native PostgreSQL iregex lookup from the dependency in pyproject.toml.
- Gap: A generic linked-archive checkpoint permits a three-day difference and a nonempty docket. Its candidate search only checks the normalized stored docket field.
- Decision: Extend the opt-in linked archive policy with a source-specific checkpoint predicate and raw-field conflict search.
- Duplication check: The source adapter interprets its published tokens and exact filing day. The engine retains the existing database and file verification steps.

Root-Cause Review:
- Symptom: A native row on the right URL can appear up to date with the wrong docket or day, and equivalent local docket spellings can escape collision detection.
- Root cause: Publisher URL identity, docket formatting and native storage are different source contracts. The generic archive path assumes URL and nearby date are enough for all document-identified sources.
- Evidence: The frozen Michigan catalogue has 647 year-spelling and 92 serial-padding variations. The deployed Michigan roster includes consolidated dockets and court-specific prefixes.
- Scope: The affected class is linked originals from the Michigan catalogue. Ordinary linked sources keep their original date tolerance, and non-opted-in archive lookups keep their existing semantics.
- Fix strategy: Enforce the source identity contract by resolving the original catalogue row before any stored-file credit. Search both native docket fields for possible duplicate families and retain the engine's literal docket identity requirement.
- Regression test: The regression tests in `cl/scrapers/test_michigan_catalogue_dispatch.py` check stored-date and docket conflicts and raw-field discovery. The existing linked and qualified archive suites cover unchanged checkpoint behavior.
- Blast radius: Source-specific opt-in. Cases with ambiguous stored docket families or inconsistent metadata remain visible holds and no other source uses the stricter rule.

## Reviewed same-day orders

Native-Code-First Review:
- Need: Admit independent Michigan orders sharing a docket and decision day without admitting revisions or duplicate copies as independent decisions.
- Search: Read `cl/scrapers/management/commands/cl_scrape_opinions.py` at ca9_edition_receipts, stored_archive_digest_matches and check_archive_docket_edition. Checked the installed Django ORM relation and the source package's catalogue and docket identity predicates.
- Native option: Use the existing operator-owned edition receipt and native public-original file verification patterns, and retain the normal native writer.
- Gap: A linked archive currently holds all same-day docket collisions. Michigan often lists separate orders as Opinion and Order with the same date, caption, and docket. Generic metadata alone cannot distinguish them.
- Decision: Extend the linked Michigan archive path with a public, operator-reviewed same-day receipt bound to each original's exact bytes and operative subject.
- Duplication check: Reuse the engine's edition receipt file reader and digest check. The existing DB, native archive, checkpoint, and writer remain authoritative.

Root-Cause Review:
- Symptom: The linked archive holds a genuine second same-docket order and would leave the published stream incomplete.
- Root cause: The source catalogue identifies its PDF URLs but does not encode the identity of the court's operative ruling. A matching docket and date may represent distinct motions, alternate PDF copies, or a new edition.
- Evidence: The Nov. 6 Wayne County docket 24-014379-CB has two official PDFs with different SHA-256 values and different operative rulings despite equal catalogue metadata. Both archive/search/reader receipts affirm the two independently imported decisions.
- Scope: The affected class is explicitly reviewed Michigan same-day orders with independent public originals. The affected path excludes unreviewed copies, changed bytes, foreign or private dockets, known superseded originals, and non-Michigan sources.
- Fix strategy: Bind the source identity contract to the reviewed original roster and both byte hashes for each independent ruling. Require all stored same-day siblings to match the receipt and public identity through the existing native archive guard.
- Regression test: `cl/scrapers/test_michigan_same_day_orders.py` contains engine regression tests for true siblings, absent receipts, changed bytes, and unlisted, private, or duplicate siblings. An EX131 public replay checks both sealed Wayne originals.
- Blast radius: Requires explicit Michigan receipt configuration. The same-day hold remains for unreviewed records and the native writer retains its existing privacy conditions.
