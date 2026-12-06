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
