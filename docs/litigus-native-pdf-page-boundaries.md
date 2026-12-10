# OCR for mixed text and image PDFs

Native-Code-First Review:
- Need: detect PDF pages that have no extracted text even when another page provides enough characters to satisfy average density.
- Search: inspected `cl/lib/recap_utils.py`, `cl/lib/tests.py`, the deployed opinion task in `cl/scrapers/tasks.py`, and the Doctor extractor in the installed package.
- Native option: reuse the existing `needs_ocr` decision and the opt-in page count already reported by the native PDF extractor.
- Gap: line splitting drops physical page separators, and averaging allows a populated page to hide multiple empty pages.
- Decision: extend the existing page-count path to inspect form feed boundaries when they agree with the known PDF count.
- Duplication check: the decision uses the existing OCR task and Doctor service, and callers still choose whether to provide a page count.

Root-Cause Review:
- Symptom: verified OCR covered four pages of an Ottawa decision but the native intake guard selected extraction of its text layer alone.
- Root cause: the density heuristic averaged 1,103 first-page characters across four pages and lost the empty physical page boundaries.
- Evidence: the archived `density-preview.json` reported four physical pages and `native_requests_ocr=false`. The original's extracted pages contain 1,103, zero, zero and zero non-whitespace characters, respectively.
- Scope: an empty physical page in a document with a verified page count and unambiguous form feed boundaries. Text-only documents, a trailing closing separator, callers that omit the page count, and unverified boundary counts retain prior behavior.
- Fix strategy: check the known physical boundaries before falling back to average density or header heuristics.
- Regression test: the unit tests cover mixed files with blank interior and final pages, optional final delimiters, complete text, missing page counts and count mismatches. Replay the archived Ottawa original's exact extraction in the EX131 engine image.
- Blast radius: the native OCR decision changes for explicit page-count callers. Existing Doctor limits, restricted-content checks, native storage, and reindex workflow continue to apply. A production rollback restores the preceding covered file.
