# Verified Tenth Circuit provider dockets

Some federal appellate provider dockets have no PACER case ID. An exact Tenth Circuit docket and provider row can anchor a stamped public GovInfo filing. The preflight and writer resolve the padded and short numbers against the court's stored docket and raw number. They require a unique public docket with provider provenance. The writer checks the docket again with its row locked, and checks the full family if a PACER case ID now exists.

A docket-bound filing has no PACER path identity. An unexplained same-day opinion still blocks creation. The existing publisher URL, both PDF checksums, reported date and output visibility remain the evidence for the new filing.

Native-Code-First Review:
- Need: Resolve stamped appellate orders whose public provider dockets lack PACER case IDs.
- Search: Examined `cl/scrapers/management/commands/cl_prepare_govinfo_filings.py`, `cl/scrapers/management/commands/cl_import_verified_govinfo.py`, `cl/search/models.py`, and the installed native appellate docket validation.
- Native option: Reuse the native Docket queryset, RECAP source policy, row locks, publisher PDF proof, and GovInfo filing writer.
- Gap: A valid provider docket with the correct court, number and raw number has a null PACER case ID, so the importer lacks its normal family key.
- Decision: Extend the native preflight and apply commands to resolve the unique public provider docket by both exact number forms and confirm its identity under the writer lock.
- Duplication check: The existing importer still owns the batch, receipts, docket and opinion saves, extraction and indexing. No new storage or query service is added.

Root-Cause Review:
- Symptom: The stamped November 30 main order in Tenth Circuit docket 26-9600 failed intake after its verified provider docket was restored.
- Root cause: The GovInfo receipt contract assumes that every valid provider docket has a PACER case ID. The upstream appellate docket model expressly allows null.
- Evidence: Provider docket 75236075 supplies the matching public appellate docket and source. Its provider entry, signed original header, document number and filed date agree. Production stores the provider's missing case ID as null.
- Scope: The affected class is exact Tenth Circuit main filings on unique public provider dockets. Counterexamples include a raw-number collision, a different court or ID, a private docket, or an unproved same-day filing.
- Fix strategy: Extend the receipt identity contract to bind null PACER receipts to the exact provider docket, repeat the match under the native row lock, and preserve existing duplicate and family checks.
- Regression test: The native unit tests in `cl/scrapers/test_govinfo_read_only_receipts.py` cover a raw-number collision, a generated local ID, a non-provider source, a different native ID, an unproved same-day opinion and a blocked family after PACER enrichment.
- Blast radius: Native GovInfo preflight and apply accept one additional validated receipt shape. Existing numeric PACER receipts and native extraction continue through the same command.
