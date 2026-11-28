Native-Code-First Review:

- Need: Repeatedly ingest exactly identified public court filings after the scheduled proof stage and recover interrupted work without duplicate opinions.
- Search: Inspected `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl/lib/recap_utils.py` and `cl/scrapers/tasks.py` in the installed engine. Checked the Library's `scripts/run_native_opinion_sweep.sh`, `scripts/verify_govinfo_filing_stamps.py`, and the production receipt adapter.
- Native option: Reuse the tested native filing adapter, docket family checks, exact official PDF and provider path identity, existing native storage, reference builders and extraction task. Retain the delta lock and native corpus ID range.
- Gap: The production adapter currently executes an extracted function inside the engine per manual batch, with a date-specific filename and receipt count bound to a hand-built plan. There is no versioned command for recurring intake and resume.
- Decision: Extend the native scraper's object builder with an explicit docket and reuse it from a bounded management command. Keep scheduler checkpoints in the Library controller.
- Duplication check: No new fetcher, storage class, policy or search indexer. The command replaces the temporary Python launcher and avoids executing a dynamic source fragment on each batch.

Root-Cause Review:

- Symptom: The nightly verifier prepares independently corroborated filings, but cases cannot become searchable nightly without repeated operator staging and publication.
- Root cause: The native scraper's identity contract infers a docket from the caption and displayed number. Multiple distinct public federal cases can share a number, and the scheduled audit lacks an intake command that accepts its independently verified docket identity.
- Evidence: The EX131 replay identified exact GovInfo and public RECAP filing content and docket identity. Existing controlled imports with explicit docket identity have produced independently visible full-text evidence while leaving provider watermarks intact.
- Scope: Verified public primary filings with exact docket, document number and unchanged bytes. Reject a restricted docket family, mismatched bytes or court, ambiguous authority and a same-day unidentified opinion. An identified different RECAP document on the same docket is a counterexample. Keep indexing and search visibility distinct from database creation.
- Fix strategy: Carry canonical docket and document identity into native opinion creation. Recheck the public docket family and existing opinion identity in a live transaction before each write. Emit per-filing JSONL events for deterministic replay.
- Regression test: The EX131 PostgreSQL integration harness exercises read-only preflight, distinct same-day filings, restriction and conflict holds, malformed receipts, and re-entry after a committed row loses its extraction dispatch.
- Blast radius: Opt-in native command only. No public API, watermark promotion, replacement embeddings or engine upgrade. Keep the standard scraper behavior for existing callers. Deployment requires separately verified exact-runtime source and independent full-text canary before enabling recurring writes.
