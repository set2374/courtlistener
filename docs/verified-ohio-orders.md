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
