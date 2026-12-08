# Importing independently qualified Ohio Supreme Court orders

Native-Code-First Review:

- Need: Accept a bounded batch of independently matched and signed Ohio originals through the native corpus writer.
- Search: Checked the installed engine command modules `cl_import_verified_govinfo.py`, `cl_back_scrape_citations.py`, and `cl_scrape_opinions.py` and their Django dependencies for an existing state filing intake path.
- Native option: Reuse the native `make_objects`, `save_everything`, identity sequence check, storage, cluster privacy flags, and Celery opinion extraction task.
- Gap: The verified federal command requires a PACER docket identity. Ohio uses a state docket number and separate signed Journal PDFs with independently verified publication receipts.
- Decision: Wrap the existing model and extraction operations in one state binding command. Use the same canonical writer and issue extraction only when appropriate.
- Duplication check: The scope adds a filing identity adapter. The existing native model, save, privacy, storage and extraction logic remain authoritative.

Root-Cause Review:

- Symptom: Source PDF qualification does not automatically load Ohio orders. A first preflight treated existing searchable orders as policy-held solely because they carry restricted indexing flags.
- Root cause: The source identity contract is distinct from a PACER case and filing number. Native indexing privacy and a blocked underlying docket are different corpus states.
- Evidence: The EX131 `ohio-engine-privacy-preflight.jsonl` artifact compared 66 exact public Journal originals against native docket, date, opinion ID, SHA-1 and separately restricted index state.
- Scope: The affected class is qualified public Ohio final orders. Existing blocked dockets, unidentified same-day opinions, noncanonical versions, wrong digest, and ambiguous docket families stay on hold.
- Fix strategy: Preserve the source identity invariant with per-docket locking and transactionally binding native inserts. An exact existing private-index opinion is returned without repeating extraction.
- Regression test: The EX131 read-only replay test matched all 66 existing native IDs and byte hashes. Candidate ingestion remains guarded by the supported native save and publisher document checks.
- Blast radius: The command is optional and its file is pinned by the Library. Production deployment and scheduled activation require the corresponding source pin and authenticated end-to-end test evidence.

## Exact existing orders on two public docket aliases

Native-Code-First Review:
- Need: Conserve exact already indexed Ohio signed originals when a provider also supplies a docket alias.
- Search: Examined the existing native Ohio disposition and privacy checks, Library visibility handler, and analogous exact-alias reconciliation in the Supreme Court read-only audit.
- Native option: Keep the existing native transaction, docket and opinion selection, unreplaced opinion status, and Library search and reader checks.
- Gap: The native Ohio command rejects a second docket row before inspecting an already held exact signed decision.
- Decision: Extend its existing-file admission only when two public aliases share the exact docket and there is one original whose signed PDF hash, source URL, filing date, text, and stored-original reference all agree. A competing same-day cluster retains the hold.
- Duplication check: The command and sweep continue to handle every Ohio filing, with no secondary importer, new writer or new matching channel.

Root-Cause Review:
- Symptom: The December 7 nightly Ohio receipt marked docket 2025-0565 ambiguous though its signed November 30 dismissal is visible.
- Root cause: Uniqueness of docket rows was treated as uniqueness of the underlying filed order even when the two source records document different dates and one order matches the exact signed original.
- Evidence: The production docket/date/digest/URL lookup and authenticated search/reader receipt identify one November 30 primary opinion. The other public docket has a February entry only.
- Scope: Two public docket aliases and a unique exact already extracted order. New orders, restricted aliases, conflicting docket forms, mismatched URL or PDF, incomplete extraction, a third alias and a competing same-day cluster are held.
- Fix strategy: Use the existing read-only exact opinion check before returning the duplicate-docket hold. Require the usual privacy consistency and prevent new intake or extraction for that family.
- Regression test: Reuse the isolated EX131 native Django/Postgres/document-extraction/indexing harness. Cover exact public and index-private orders, different URL, different hash, absent text, a third alias, same-day competing cluster, and a policy-held alias.
- Blast radius: Existing Ohio receipt state for exact original replays. The previous command and source pin form the rollback pair.

The reviewed command SHA-256 is `e0b5c6d8e7fe9345a71bf8a7894d19c76bd2aeae362a687a95da1debb6a6d772`. Install that command and its matching Library source pin together under the existing sweep and provider writer locks. Restore the previous command and pin together to roll back.
