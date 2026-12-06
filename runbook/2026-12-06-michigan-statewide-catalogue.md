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
