# Checkpoints for qualified publisher archives

Native-Code-First Review:
- Need: Keep exact original checkpoints for historical publisher URL variants while continuing through verified cases when one existing row is inconsistent or private.
- Search: Checked cl/scrapers/management/commands/cl_scrape_opinions.py, the installed EX131 native controller and its storage and duplicate-check dependencies, and the replay results for the Delaware Superior register. The engine already writes originals with Django storage and previously restored one Delaware file at its recorded path.
- Native option: Extend the native checkpoint, content validation, duplicate check, and per-source incomplete verdict.
- Gap: The checkpoint looks up one URL spelling by default. An opt-in source whose archive includes legacy spellings needs a safe way to reuse those records and count unresolved rows.
- Decision: Extend the existing native archive checkpoint for sources that qualify the original. Reuse the native writer and storage and leave other checkpoint behavior intact.
- Duplication check: There is one native write path and one completeness verdict. Aliases and hold accounting are inputs to the existing checkpoint.

Root-Cause Review:
- Symptom: The larger Superior register includes duplicate file pointers and conflicting or privacy-held existing rows. A single strict conflict terminates an otherwise verifiable archive scan.
- Root cause: The source conservation invariant assumes one URL spelling and one valid active copy for every publisher original. Database editions may record legacy spellings or a same-day decision from a different source.
- Evidence: The 1,158-row EX131 archive includes older HTTP and HTTPS aliases and public, private and conflicting copies. The live read-only preview identified 788 single, public exact-identity rows with absent originals. There are distinct verified same-docket, same-date originals with separate publisher IDs. The replay establishes exact publisher, docket and filing identity before treating a row as covered.
- Scope: The affected class is archives that opt into original qualification and provide their own publisher alias and docket-family rules. Standard state sources and the Puerto Rico ledger preserve their existing behavior.
- Fix strategy: Enforce the publisher identity and original-byte invariant. Resolve scoped aliases, count exact public copies once after verifying the stored original when multiple copies exist, keep conflicts on hold, restore an absent exact public original only if its current publisher bytes and all existing path references agree, compare new original hashes, and allow distinct same-day publisher originals only when their existing editions belong to the same verified docket family.
- Regression test: The unit test in cl/scrapers/test_qualified_archive.py exercises exact alias control, byte conflicts, held private copies, original-file restoration and refusal, unrelated same-day editions, and continuation after a single unresolved record. The existing Puerto Rico and original-qualification tests also exercise the shared controller.
- Blast radius: The opt-in source keeps eligible writes while reporting a failing source verdict for holds. Roll back the exact shared command under the same writer locks. Never release privacy restrictions, move provider watermarks or recreate historical vectors.
### Reserve a distinct file for each qualified original

Native-Code-First Review:
- Need: Store a new verified original without occupying a missing file still referenced by an older opinion.
- Search: Reviewed the native `make_objects`, `Opinion.local_path`, `make_upload_path`, and incrementing storage allocator.
- Native option: Keep Django's existing name generation and storage operations. Use the verified publisher URL and digest to name the file and check the native opinion references before saving.
- Gap: The display-name allocator checks whether a physical filename exists. It cannot see a database reference whose file is missing.
- Decision: Give the opt-in qualified archive an identity-derived filename and check the exact file digest on checkpoint reads.
- Duplication check: The existing native writer, storage backend, and checkpoint still own the files. No new storage location or loader is introduced.

Root-Cause Review:
- Symptom: A Delaware replay assigned the same file path to two independent signed orders and a later checkpoint could accept the older reference on the strength of file existence.
- Root cause: The existing storage allocator checked file existence without consulting persisted `local_path` references, while a single checkpoint reference was not digest-checked.
- Evidence: EX131 observed opinions 11146124 and 2147449739 sharing the display-name path with different recorded SHA-1 digests. The old path was absent before the replay. The new verified file matches opinion 2147449739 only.
- Scope: The opt-in qualified publisher archive. All other native file naming continues through the existing storage path. Exact files left after an interrupted archive write can be reused by digest.
- Fix strategy: Resolve an archive filename through the native FileField using publisher URL and content digest. Refuse a conflicting row or file, and verify every candidate checkpoint's actual file digest.
- Regression test: Verify distinct archive names, rejection of a missing database-reserved path, exact interrupted-write reuse, rejection of a conflicting object, and a single stale reference with different physical bytes.
- Blast radius: Only qualified archive file writes and the archive checkpoint. A recovery retains all database identities and the verified bytes as it moves a conflicting new file to its own path.

### Exact Delaware docket and caption within a docket family

Native-Code-First Review:

- Need: Ingest a verified public original when only one native docket has both the literal publisher docket and the same ordered caption.
- Search: Reviewed `check_archive_docket_edition`, `get_existing_docket`, `make_objects(resolved_docket=...)`, native caption harmonization, and the EX131 roster and docket readbacks.
- Native option: Use the writer's existing resolved-docket option and its native caption harmonizer. Keep the native storage, extraction, and index path.
- Gap: The archive check treats every repeated docket token as indeterminate even when a single native docket matches the complete identity. The ordinary lookup chooses a row when several raw identifiers match.
- Decision: Admit only the Delaware cases with one exact raw and display docket, an exact ordered caption after native normalization, and a public family with no incompatible same-day version. Pass that explicit docket to the normal writer.
- Duplication check: No new docket resolution service, storage path, or native import pipeline is added.

Root-Cause Review:

- Symptom: Verified public orders 398350 and 383580 stayed held because other native dockets share their numeric tokens.
- Root cause: A count of token matches does not establish whether the full official docket number and parties identify one native row.
- Evidence: Delaware register and original 398350 identify River Valley Ingredients and American Proteins at N19C-12-160 PRW CCLD, native docket 70691760. The similar numeric docket 60223116 is a different case. Original 383580 identifies Tilton and Stila Styles at N23C-02-088 SKR CCLD, native docket 71279980. Its shorter docket alias is a different native record. Neither family has a conflicting opinion on the original's date.
- Scope: Only the qualified Delaware Superior archive. Multiple exact rows, reversed or mismatching parties, unknown or restricted records, and other same-day versions stay held.
- Fix strategy: Check every family member for restrictions and every same-day native opinion before using the selected docket. Preserve the selected docket's existing identity and metadata.
- Regression test: Cover the exact-caption case, multiple exact rows, party order, other courts, a blocked alias, and a same-day edition bound to a different docket. Verify the selection is passed to the existing writer.
- Blast radius: Only the Delaware Superior archive's opt-in docket binding. Source URL, precedent status, privacy policy, and provider promotion remain governed by the existing checks.

### Delaware CCLD same-day editions

Native-Code-First Review:
- Need: Ingest complete sets of verified same-day CCLD decisions when a publisher separates the judge tag with a hyphen in one row and a space in another.
- Search: Reviewed `cl/scrapers/management/commands/cl_scrape_opinions.py` and `cl/scrapers/utils.py`, and inspected the installed source engine's Delaware `juriscraper/opinions/united_states/state/delsuperct.py` package and its public archive receipts on EX131.
- Native option: Reuse the archive edition grouping, native singleton docket resolution, stored original checkpoint, privacy guards, and existing writer.
- Gap: The edition key contains the literal catalogue docket, so both spellings can separate decisions of the same case.
- Decision: Extend the current grouping for fully specified CCLD dockets with identical complete ordered captions and dates. Require matching native display and raw identifiers before using an existing alias.
- Duplication check: No second writer, docket merge, source parser, or archive.

Root-Cause Review:
- Symptom: A qualified Delaware opinion was held while two prior originals for the same published case and date were already present.
- Root cause: The source docket uses a different separator before the same three judge initials. The exact archive edition invariant did not distinguish this narrow notation from a conflicting docket identifier.
- Evidence: `delaware-same-day-evidence.QSGwDXna` contains all three verified publisher originals and the corresponding native docket and edition checks.
- Scope: The affected class is Delaware Superior CCLD cases with a complete civil identifier, exact judge initials, ordered caption parties and decision date. Counterexamples include duplicate docket families, protected siblings, mismatched captions and unlisted editions.
- Fix strategy: Preserve the source identity invariant by using complete docket and caption fields to link the two published spellings. Resolve the unique verified existing docket through the same-day checks, then bind its checkpoint to the same publisher URL, date and physical digest.
- Regression test: Unit tests cover the stored original, conflicting raw docket and caption, protected sibling, and edition outside the publisher register. A read-only production replay checks the complete same-day cohort.
- Blast radius: The controller change affects only the qualified Delaware archive path. Keep prior digest authorization, existing privacy holds and the rollback controller.
