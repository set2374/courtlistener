# Native intake of Connecticut Board text

Native-Code-First Review:
- Need: preserve verified official Connecticut Board text, provenance, and index privacy in scheduled native intake.
- Search: inspected cl/scrapers/management/commands/cl_scrape_opinions.py, cl/lib/privacy_tools.py, the installed Juriscraper publisher adapter, and the related verified text intake in cl/scrapers/management/commands/cl_import_verified_georgia_opinions.py.
- Native option: reuse the existing storage checkpoint, text extension handling, privacy classification, and native citation task.
- Gap: the linked-original path hardcodes PDF extraction. The Board publishes official HTML whose complete normalized article is the native text original.
- Decision: extend the existing linked document checkpoint and reuse content-addressed storage with a narrowly registered text source and the installed privacy function. Keep the existing PDF extraction handler for PDF publishers.
- Duplication check: the source adapter supplies verified text; this worker continues to own identity, privacy, storage, and indexing.

Root-Cause Review:
- Symptom: the Board's discoverable 2026 opinions required a verified manual import and could not enter the scheduled native pipeline.
- Root cause: the downstream intake invariant assumed PDF bytes and the existing checkpoint assumed a publication designation which Board opinions do not carry.
- Evidence: the official nine-article cohort passed exact native reader and search checks, including index privacy. The source worker companion qualifies the publisher caption, tribunal, date, and recorded docket set before the original is saved.
- Scope: the affected class is the registered Connecticut Board source. Counterexample: a text declaration from another site, a private identifier in the source article, or a PDF original, which keeps the existing extraction code.
- Fix strategy: enforce the publisher identity invariant at intake, use the archive's existing text storage option, and apply native privacy classification before saving visible opinion text.
- Regression test: the fixture and integration test in cl/scrapers/test_linked_publisher_originals.py assert exact text, PDF provider behavior, pre-save native privacy, and rejection of unexpected text sources or sensitive identifiers.
- Blast radius: no schema, vector inventory, external API, or schedule semantics change. A failed register or changed opinion is held for verification with its existing record intact.
