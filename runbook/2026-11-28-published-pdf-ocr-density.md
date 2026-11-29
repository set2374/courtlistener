# Use native text density for publisher PDFs

Native-Code-First Review:

- Need: Detect PDFs whose sparse embedded text hides complete page images, and process them with native OCR.
- Search: Inspected installed `cl/scrapers/tasks.py`, `cl/lib/recap_utils.py`, the existing Doctor extraction response and the published ATRC and GovInfo intake paths.
- Native option: Reuse the existing page-count argument to needs_ocr, the native OCR service, and the existing Celery app and citation/index workflow.
- Gap: The extraction task omitted the native page count, so a PDF without recognized page stamps had to lack all text before OCR could be selected.
- Decision: Extend the existing native task with an independent opt-in to apply the same native density check to verified publisher PDFs.
- Duplication check: The change selects an existing check and OCR service. It adds no text extractor, queue, or index writer.

Root-Cause Review:

- Symptom: The ATRC canary found an authentic one-page order whose native extraction truncated the opinion to a 92-character embedded layer. Reusing the native driver with its page count recovered 612 characters from the same exact archived PDF.
- Root cause: The underlying native extraction contract did not pass through a count the OCR eligibility function already accepts. Without page markers, its default fallback treats any embedded text as sufficient.
- Evidence: Live deployment verification, exact PDF hashes, the one-page recovery receipt, and installed native extraction code. Separate scanned GovInfo examples also have a short embedded layer relative to their page counts.
- Scope: The affected class is independently verified publisher PDFs with an incomplete embedded layer, including files without standard PACER markers. Ordinary registered scrapers keep existing OCR routing; adequate text, non-PDF files, and missing page counts are counterexamples.
- Fix strategy: Extend the native source contract to opt in to the existing page-density check and feed it the native extractor's own page count, retaining the current native OCR pipeline.
- Regression test: The targeted unit test drives the actual native extraction task for a sparse publisher PDF, adequate PDF text, an unmodified legacy call and a non-PDF. EX131 checks dispatch from both reviewed publisher paths.
- Blast radius: The existing GovInfo bound still limits six-file batches. The active worker must accept the optional task argument before producers are promoted. A production canary reprocesses the exact already-held public ATRC original and verifies the OCR body and Library visibility.
