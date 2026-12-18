# Native verified public opinion body recovery

Reuse Review:
Need: recover exact public opinion originals after the ordinary native extraction failed the source completeness check.
Search: existing native `extract_opinion_content`, `needs_ocr`, `pdf_text_layer_is_damaged`, Doctor document and RECAP microservice calls, and existing source/index replay.
Native option: extend the native publisher PDF recovery decision and call the existing Doctor RECAP endpoint with its explicit physical-page option, using native storage and citation tasks.
Gap: sparse or corrupt first-pass text and mixed publisher PDFs can be held indefinitely, while an ordinary recovery response does not prove physical page count or absence of invalid control/CID glyphs.
Decision: use the existing publisher-PDF path with strict corrupt-glyph checks and the reviewed physical-page response contract for damaged or independently identified incomplete bodies. An explicit bounded recovery parameter permits a source-proven original to be re-extracted using that native path. Keep ordinary recovery for otherwise valid mixed PDFs and the existing nonpublisher path.
Duplication check: no new corpus writer, PDF parser or indexer. The native task owns all storage and downstream citation/index operations.

Root-Cause Review:
Symptom: verified federal public originals remain held for missing or damaged page bodies although the original PDF is preserved.
Root cause: the prior recovery validator accepts only an ordinary OCR Boolean and global nonempty body; it cannot establish that every visible physical page is recovered and may accept a damaged glyph layer.
Evidence: native Doctor source commit e907961f380640d47dba5cb54b5d46881431b677 and its independent exact-source comparison of 45 federal originals. Forty-two passed the existing filing completeness classifier and the native worker stored and indexed all 42 twice in the isolated EX131 source-engine fixture with exact original hashes, page counts, reader text and vector preservation. The two native task regressions passed, including refusal of missing physical marker, conflicting count, missing physical boundary and damaged or CID text. The three other source editions require separate source-specific reconciliation.
Scope: publisher PDF recovery only; the previous ordinary extraction and nonpublisher behavior are preserved. Physical recovery must carry the explicit marker, actual page count matching the first native response where present, physical separators and clean nonempty body.
Fix strategy: extend the existing native task, retain the native data pipeline and refuse malformed physical responses. A source-proven bounded operator request can force the physical variant without replacing the original.
Regression test: native task source tests and exact public-original replay on EX131, including repeated extraction and isolated native search.
Blast radius: exact native worker source offer; activation requires matching Doctor capability and reviewed source pin compatibility. The current task can be activated in the existing controlled service process after pending exact-source operations safely yield.
