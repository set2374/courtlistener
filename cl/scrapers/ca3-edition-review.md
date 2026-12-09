# Third Circuit publisher editions

Native-Code-First Review:
- Need: Check each decision in the rolling Third Circuit lists without creating duplicate active opinions when the issuing court republishes an existing PDF URL.
- Search: Read cl/scrapers/management/commands/cl_scrape_opinions.py and cl/scrapers/DupChecker.py, checked the declared Django dependencies in pyproject.toml, and exercised the installed Django query capability in the pinned EX131 image.
- Native option: The existing intake already identifies downloaded originals by digest and records a per-source completeness error for invalid documents.
- Gap: The digest check establishes identical bytes, but cannot tell that different bytes at the same publisher URL belong to a previously held opinion.
- Decision: Extend the existing document validation with a court-bound current URL and digest check before invoking the existing duplicate handler.
- Duplication check: The intake command uses its current opinion model, downloader, error handler and completeness report. The change adds no alternate writer, source crawler or index path.

Root-Cause Review:
- Symptom: The latest official PDF for docket 26-1486 includes a substantive correction while using the same URL as the retained opinion.
- Root cause: The issuing court's source invariant is that an existing publisher URL can serve revised bytes independently of the rolling register. A content digest changes with the bytes, so digest-only deduplication can create a second active version.
- Evidence: Compared the complete current publisher PDF with the retained native text and checked the exact EX131 production baseline. The original command failed the changed-bytes test.
- Scope: The official precedential and nonprecedential Third Circuit adapters. New and unchanged documents continue through the existing digest path.
- Fix strategy: Enforce the source identity invariant by detecting a different digest on the current same-court opinion at the exact publisher URL. Report the conflict through the existing invalid-document handling and continue checking other rows.
- Regression test: The cl/scrapers/test_ca3_edition_gate.py and cl/scrapers/test_ca9_feed.py test suites passed 14 isolated EX131 checks covering same-locator changes, unchanged files, other sources, and the existing Ninth Circuit behaviors.
- Blast radius: Confined to the Third Circuit rolling lists. The active command is a reversible native deployment and changes no existing opinion or vector.
