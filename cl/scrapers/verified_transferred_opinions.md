# Verified public transfer receipts

Native-Code-First Review:

- Need: Persist a public Nevada transfer order under the issuing docket even when the independently verified court publication appears in the receiving court's register.
- Search: Checked installed native capabilities in `cl/scrapers/management/commands/cl_import_verified_govinfo.py`, `cl/scrapers/management/commands/cl_prepare_govinfo_filings.py`, and `cl/scrapers/management/commands/cl_scrape_opinions.py` for the receipt, filing identity, and resolved docket interfaces.
- Native option: Extend the verified import command and pass the existing resolved docket through native opinion creation. Use the same model, text extraction, and index dispatch.
- Gap: The existing Florida receipt takes court identity from the PDF URL domain. It also requires a native docket case name even when an independently verified court caption is available.
- Decision: Extend the existing receipt command with both source roles. Bind the Nevada filed PDF URL and issuer docket to an independently checked Florida public source receipt. Pass the verified name to the opinion cluster only when the existing public docket has no caption.
- Duplication check: The same command and disposition checks continue to handle identity allocation, privacy, duplicate detection, model writes, and indexing.

Root-Cause Review:

- Symptom: A documented November 18 Nevada order appeared on a Florida register and was absent from the Nevada case-law holdings.
- Root cause: The receipt contract equated the source that published the copy with the issuing court and assumed the provider supplied a docket caption in both public records.
- Evidence: The public register PDF and the independently authenticated Nevada filed PDF agree on the complete decision after checking each issued ECF stamp. Both metadata records resolve to the same Nevada PACER case and have a blank case name.
- Scope: The receipt class covers Nevada civil transfer decisions with an independently verified issuing filed copy, an official receiving Florida publication, and a single public native docket. Attachments and uncertain or blocked docket matches are held.
- Fix strategy: Validate the issuing and receiving source roles separately and check the Nevada case and document numbers against the receipt and resolved native docket. Use the corroborated name only on the new cluster. Store the verified filed copy and expose the equivalent official court publication as the reader link.
- Regression test: The unit test in `cl/scrapers/test_govinfo_read_only_receipts.py` checks conflicting court, PACER identity, docket number, caption, date, attachment, and privacy evidence. The shared Florida receipt tests cover compatibility. Replay the verified Nevada packet against a read-only database transaction.
- Blast radius: Only receipts with the new bounded source shape can use the caption fallback. Existing docket records, provider watermarks, and prior source-specific validation remain unchanged.
