# Reviewed Nineteenth Circuit original checkpoints

Native-Code-First Review:
- Need: Recognize already stored case-law originals with an index privacy marker during the native nightly checkpoint.
- Search: Reviewed the active scraper and `cl/scrapers/management/commands/cl_scrape_opinions.py`, including the qualified archive checkpoint and Delaware index-private original handling, and exercised the installed native controller on EX131.
- Native option: Reuse the native checkpoint identity, access flag checks, exact-digest checks and original path verification.
- Gap: The existing policy accepts the valid index-private flag combination for Delaware alone. Four reviewed Nineteenth Circuit originals were rejected despite exact authenticated native readback.
- Decision: Extend the existing checkpoint. Require an exact, reviewed canonical URL, native opinion ID and SHA-1 for the Nineteenth Circuit. Keep the existing conditions on the relationship, date, docket, text, visibility flags and stored original.
- Duplication check: An optional receipt feeds the existing checkpoint. No new original copy, writer, visibility logic or classifier.

Root-Cause Review:
- Symptom: The nightly rehearsal held four searchable archive opinions with a valid index privacy marker.
- Root cause: The native checkpoint policy treats this flag combination as valid only for Delaware even though the documented native visibility state is also used for other court originals.
- Evidence: The read-only EX131 rehearsal identified exact hashes, matching courts and filing dates, and complete extracted text. Independent authenticated reader checks preserve the index privacy state.
- Scope: The affected class is the four registered Nineteenth Circuit county source IDs when a reviewed receipt binds the canonical URL to a specific stored native opinion and digest. Docket restrictions, unreviewed flags and source aliases fail the existing checks.
- Fix strategy: Extend the checkpoint invariant to the exact reviewed receipt and continue to check the existing visibility flag combination, court, filing date, full docket identity and stored digest.
- Regression test: The EX131 read-only canary resolved all 220 verified archive opinions. A mismatched digest fixture caused the four flagged originals to be held again.
- Blast radius: Only the native checkpoint for this source reads these receipts. Records retain their existing flags. Roll back by restoring the prior controller revision and scraper configuration.
