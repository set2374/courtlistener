# Native ingestion from a complete public court register

Native-Code-First Review:

- Need: Ingest the full public register on each sweep and preserve the court's date and docket while extracting OCR and citations.
- Search: Inspected `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/scrapers/DupChecker.py`, `cl/scrapers/tasks.py`, the exact deployed task, and the installed Juriscraper package and native register adapter on EX131.
- Native option: Reuse the existing per-crawl duplicate policy and the deployed native extraction option that preserves publisher metadata.
- Gap: The controller's full-crawl option applies to the entire invocation. Earlier duplicate rows can prevent a page-complete register from yielding later entries, and the worker reparses publisher metadata.
- Decision: Extend the native site capabilities to select the existing full-crawl policy and the existing metadata-preserving task argument independently.
- Duplication check: Both opt-ins select existing production behavior, with the existing downloader, queue, OCR, citation extraction, and indexing.

Root-Cause Review:

- Symptom: The nightly scrape can skip a new entry after an existing order and require the extraction worker to reimport a publisher adapter to parse already-authoritative metadata.
- Root cause: The native duplicate invariant assumes newer decisions precede all undiscovered decisions. The listing hash is derived from case names, and the OCR task calls a second metadata pass by default.
- Evidence: `cl/scrapers/DupChecker.py`, the deployed `cl/scrapers/tasks.py` opt-in, and the archived three-page official register show 17 signed public PDFs with the same case identity.
- Scope: The affected class is sources with a bounded complete archive and filing dates that can precede posting. The default path for existing sources and explicitly requested manual full crawls is preserved.
- Fix strategy: Extend the native source contract at the controller so the publisher's explicit site capabilities, reusing native full-crawl deduplication and the existing extraction option without altering live scope for ordinary scrapers.
- Regression test: Focused unit tests in `cl/scrapers/tests.py` verify ordinary, manual and per-source crawl behavior and exact task arguments. EX131 tests conserve all 17 published decision URLs and cover access refusal.
- Blast radius: These opt-ins apply only to enabled matching publishers. A deployment checks the existing task capability, preserves already extracted data, and can roll back adapter activation and controller code together.
