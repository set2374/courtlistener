# Ninth Circuit consolidated docket continuation

Native-Code-First Review:

- Need: qualify the full set of appellate dockets stated in the official consolidated decision caption.
- Search: the existing native `cl_scrape_opinions.py` Ninth Circuit URL, publication, caption, and exact companion comparison code, and its existing CA9 regression tests. Checked the installed native controller at `/opt/litigus/source-engine/cl/scrapers/management/commands/cl_scrape_opinions.py`, the actual EX131 container Python site-packages for Juriscraper and its installed standard-library `unittest` runner, and the native PDF text extraction already used by the provider.
- Native option: `ca9_companion_urls` already checks the court heading, filing date, publication stream, cover panel boundary, and appellate docket identity.
- Gap: its docket expression matches only a labeled single-line list. The publisher also places additional numbers on immediately adjacent aligned lines under a plural heading.
- Decision: extend only the existing caption extraction and share its established docket-list expression. Retain all existing identity and edition checks.
- Duplication check: no additional scraper, database path, indexing path, or companion matching implementation is introduced.

Root-Cause Review:

- Symptom: both Ninth Circuit memorandum collectors reject the publisher's December 18, 2026 PDF for 22-1613.
- Root cause: the native source identity invariant requires a docket printed in the appellate caption; its source grammar omits the general aligned continuation class. The exact caption lists 20-73816 after `Nos.` and 22-1613 on the immediately following line at the same text column; native extraction previously recognizes only 20-73816.
- Evidence: the official PDF https://cdn.ca9.uscourts.gov/datastore/memoranda/2026/12/18/22-1613.pdf contains two pages and both numbers at column 53 in its layout text. Current sweep 20261219T005333Z rejects that PDF in both memorandum streams. The corrected current PDF check qualifies both exact publisher URLs.
- Scope: the affected class is plural appellate caption dockets on contiguous, identically aligned lines before the cover panel boundary. Excludes singular labels, nonadjacent or misaligned lines, agency numbers, body citations, unrelated text, and distinct suffixed publication editions.
- Fix strategy: repair the native source grammar by extending the existing native docket loop with an adjacent aligned number-only continuation check and keep all original URL, heading, date, stream, and edition validation.
- Regression test: four new source tests and nine existing Ninth Circuit tests pass on isolated EX131 with the reviewed controller, plus the current official PDF. The larger prior suite has one outdated privacy-hold test failure also reproduced on the unmodified controller. All other 40 tests in the larger corrected run pass.
- Blast radius: changes only the existing Ninth Circuit caption gate. Exact companion body comparison and source edition preservation remain mandatory. A reviewed native source-file rollback restores the prior behavior without changing any watermarks or reclassifying records.
