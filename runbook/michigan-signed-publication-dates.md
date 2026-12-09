# Michigan Business Court original dates

## Root-Cause Review

- Symptom: the December 9 native sweep put seven recent signed opinions on hold because their verified original dates precede their catalogue dates by one to five days.
- Root cause: the adapter assumed catalogue and original dates matched. The publisher's administrative memorandum gives courts seven days from entry to transmit opinions.
- Evidence: the retained December 9 publisher catalogue, eight captured PDFs, and the original qualification receipts. Six Oakland opinions have court-session dates before listing and one Muskegon opinion has a dated judge signature five days before listing.
- Scope: qualified Michigan Business Court PDFs with a publisher URL, matching issuing circuit and labelled docket, and a verified issue or filing date in the seven days preceding listing. Future dates, older dates, unexplained or ambiguous earlier dates, drafts, and mismatched dockets remain held.
- Fix strategy: use the existing provenance checks to verify the actual date in the original. Keep exact-day behavior, and require one verified earlier date when it differs. The native checkpoint uses the same window when checking an indexed original.
- Regression test: exact dates, judge signatures, dated sessions, date punctuation in extracted signed pages, the endpoint of the seven-day window, and mismatches beyond or after the listing.
- Blast radius: the Michigan adapter opts into the wider linkage window. The other linked archive adapters retain their existing checkpoint behavior.

## Native-Code-First Review

- Need: separate publisher listing date from the verified judicial decision date.
- Search: inspected `michigan_business_catalogue.py`, `michigan_business_identity.py`, the native linked-archive checkpoint and existing signature tests.
- Native option: issuer and docket identification, original date provenance matching, and native storage digest checks.
- Gap: the qualification compared only one requested date.
- Decision: reuse the existing date-provenance matcher with a bounded earlier window.
- Duplication check: the collector, reader, writer, and index paths are shared with the existing adapter.
