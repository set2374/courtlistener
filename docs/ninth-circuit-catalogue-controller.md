# Native Ninth Circuit catalogue handling

Native-Code-First Review:
- Need: Index the court's rolling catalogue through the same verified native decision path as the current feeds, including independently filed orders with publisher filename suffixes.
- Search: Inspected cl/scrapers/management/commands/cl_scrape_opinions.py, cl/scrapers/DupChecker.py, the CA9 catalogue adapter and the native qualified-original storage helper.
- Native option: Reuse the existing exhaustive traversal, exact digest check, signed cover binding and opinion writer.
- Gap: The native CA9 scope recognizes two RSS module IDs and unsuffixed filenames only, while the court catalogue also contains dated order PDFs with a filename suffix.
- Decision: Extend the verified scope to both catalogue module identities and valid suffixes. Restrict a suffixed order's duplicate lookup to its precise URL after the content digest check, and use the existing digest-qualified file reservation.
- Duplication check: The same native pipeline persists, extracts and indexes all decisions. No second writer or storage implementation is added.

Root-Cause Review:
- Symptom: A complete traversal of a current feed still misses available decisions, and treating separate PDFs sharing a docket and date as one edition can omit orders.
- Root cause: The source roster is capped, and the publisher's dated filename is the edition identity within a docket rather than merely the docket number.
- Evidence: Ten distinct restorable decisions were present beyond the capped feeds. A separately titled order on the court's paginated catalogue has a valid dotted date and docket but a suffixed PDF path.
- Scope: The affected class is the existing Ninth Circuit feeds and public catalogue. Same-docket same-date files with distinct confirmed names remain independent; proven byte duplicates and previously verified companion URLs retain the existing behavior.
- Fix strategy: Maintain the source identity invariant by routing both catalogue modules through the verified writer and reserving each PDF by source URL and digest.
- Regression test: Exercise suffixed URLs through the native companion check, different editions within the same day, the exhaustive completion path and the previous Delaware and Puerto Rico checkpoints.
- Blast radius: The native Ninth Circuit controller only. Preserve current checkpoints, historical vectors and permissions; revert this exact controller and package pin to roll back.
