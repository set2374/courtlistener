# Read-only GovInfo companion receipts

Native-Code-First Review:
- Need: Reuse a verified existing same-day filing as evidence for a pending published filing.
- Search: Inspected cl/scrapers/management/commands/cl_prepare_govinfo_filings.py and cl/scrapers/management/commands/cl_import_verified_govinfo.py alongside the existing staged intake ledger. Verified installed native command hashes on EX131 and checked the installed Django container for PDF library dependencies.
- Native option: The native case-day resolver, transactional importer, and existing writer locks establish docket identity and disposition.
- Gap: The latest publisher PDF may have a new digest even when the existing official filing remains readable and unchanged.
- Decision: Extend the native resolver to return its docket receipt for unresolved same-day holdings and allow an exact read-only companion ID checked by the existing importer.
- Duplication check: The original resolver, parser, importer, and search indexing remain the only execution paths.

Root-Cause Review:
- Symptom: Five current Pennsylvania federal decisions were stranded behind four previously verified opinions on their docket dates.
- Root cause: The same-day source revision invariant meant the intake could use only current archive files as proof of an original held filing. The publisher had reserialized four identical filings.
- Evidence: Production readback paed-native-witness-proof.cNm5je5Q/readback-proof.sha256 establishes the four held originals and five distinct published orders.
- Scope: Public official companion receipts for the same court, PACER case, docket, and file date. Protected, missing, or mismatched holding identities stay held.
- Fix strategy: Enforce the native identity invariant by constraining each historical receipt to an already held opinion and fail its case-day closed if native disposition no longer confirms the exact holding.
- Regression test: The unit test cl/scrapers/test_govinfo_read_only_receipts.py covers exact, missing, mismatched, and policy-held companions on EX131.
- Blast radius: A failed historical identity holds its docket-day. Regular batches maintain the old wire representation, and a legacy importer is rejected before sending a new read-only batch.

## Southern District of West Virginia filing receipts

Native-Code-First Review:
- Need: Import six official decisions whose first-page court stamps and independently resolved native dockets confirm an unfilled coverage gap.
- Search: Checked the installed district Site registry, cl/scrapers/management/commands/cl_scrape_opinions.py, cl/scrapers/management/commands/cl_import_verified_govinfo.py and the Library's scripts/verify_govinfo_filing_stamps.py and scripts/stage_govinfo_intake.py.
- Native option: Reuse verified filing receipts, bounded PDF staging, the native docket-family and opinion disposition, and make_objects/save_everything.
- Gap: The independent public PDF directory is missing from native source admission. Its filenames lack a dependable filing identity. The court-stamped docket is needed at the native admission boundary.
- Decision: Extend the existing importer to admit only the verified court publisher hostname and path for wvsd, requiring a proven docket value in the receipt. Bind that value back to the unique native docket and enforce the direct-source privacy and duplicate gates.
- Duplication check: Extend one intake command with source admission and docket corroboration. Existing files, storage, search and extraction remain in use.

Root-Cause Review:
- Symptom: Six stamped current-year court orders map to unique native dockets with no matching opinion or RECAP entry.
- Root cause: The native source admission contract excludes the court's official opinion archive. The court is also outside the GovInfo publisher roster and has no installed district scraper.
- Evidence: Archived year filter conserves 20 links. exact-filing-proof.sha256 records original digests, court stamps, and read-only native docket results for the missing orders.
- Scope: First-page ECF stamped civil and criminal orders from the exact official public opinion directory, on one unique public native docket per filing. Compound cases, ambiguous native families, malformed URLs, historical aliases, and privacy holds demand resolution before admission.
- Fix strategy: Extend the source admission contract with exact publisher and native docket corroboration using the existing host-side verifier. Reuse existing sequence, checksum, duplicate, extraction and transactional paths.
- Regression test: EX131 test cases cover new scope acceptance, wrong source, docket mismatch, missing corroboration, cross-source scope, and blocked or ambiguous families. Read-only preflight binds the actual six originals.
- Blast radius: Scoped support in the existing native intake command. Activate only alongside the reviewed Library source verification and approved native source pin.

### Court-encoded filenames

Native-Code-First Review:
- Need: Verify official West Virginia PDF URLs containing ordinary court-encoded filename characters.
- Search: Inspected cl/scrapers/management/commands/cl_import_verified_govinfo.py and the existing Library archive validator. Python's installed urllib.parse.unquote validates UTF-8 without fetching a URL.
- Native option: Reuse exact-origin admission and the standard filename decoder.
- Gap: The original regex recognized encoded spaces only, although the same publisher uses additional encoded punctuation.
- Decision: Extend the same filename gate and perform one strict decoding check for path delimiters and controls.
- Duplication check: Existing native admission and docket corroboration remain the one intake path.

Root-Cause Review:
- Symptom: A verified 2025 criminal order failed the official-URL identity test because its single publisher filename encoded punctuation.
- Root cause: The source admission contract encoded one observed spelling of URL spaces, excluding other valid same-directory filenames.
- Evidence: The wilder-exact-proof.sha256 source report binds document 46 to the exact published PDF link, docket number and native family.
- Scope: Same HTTPS host and PDF directory with one filename segment. Encoded control characters, delimiters, additional encoding and malformed bytes remain invalid.
- Fix strategy: Validate the source directory and URI filename framing before decoding once and checking the decoded filename.
- Regression test: Test escaped court filename punctuation and rejected path separators, controls, and malformed UTF-8 on EX131.
- Blast radius: Changes only the existing West Virginia PDF URL validator. No change to GovInfo, Florida, filing evidence or native policy checks.

### Defendant-specific criminal filings

Native-Code-First Review:
- Need: Admit a public West Virginia criminal decision on the defendant docket that the court's archive and original caption both identify.
- Search: Checked the existing `cl_import_verified_govinfo.py` docket verifier, the native `federal_defendant_number` field, and exact docket-entry and RECAP matches in production.
- Native option: Reuse the docket identity resolver, the original public PDF receipt, and the native defendant number stored on each docket.
- Gap: The original ECF stamp identifies the base case. Several public native dockets share that base case and the lead defendant's case name.
- Decision: Extend the existing West Virginia receipt with the corroborated defendant number and require a unique native binding at application time.
- Duplication check: The existing importer verifies the receipt and performs every write. The defendant field avoids a parallel docket resolver or writer.

Root-Cause Review:
- Symptom: Four public stamped criminal opinions remain held even though the published caption and archive agree on a specific defendant.
- Root cause: The public source and native docket model encode defendant scope separately from the base docket number on the ECF stamp.
- Evidence: EX131 `docket-audit-proof.sha256` and `corroborate-entry-proof.sha256` capture matching original captions and one native defendant number per filing.
- Scope: Explicitly numbered West Virginia criminal defendants with unique public native bindings. Unnumbered and conflicting criminal docket families, blocked case families, and unknown same-day holdings remain protected.
- Fix strategy: Validate the corroborated defendant number in the existing receipt contract and resolve its current docket before writing. Check sibling dockets for competing holdings.
- Regression test: The native receipt tests verify wrong defendants, duplicate defendant dockets, privacy flags, and an unknown same-day holding on a sibling docket.
- Blast radius: Scoped to explicit West Virginia defendant receipts. Previously staged receipts retain their original format and admission rules.
