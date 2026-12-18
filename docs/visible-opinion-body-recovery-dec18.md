# Public opinion physical-page recovery

Reuse Review:
Need: recover public PDF body text when the embedded layer is corrupt, form widgets are not rendered, or an exhibit is rotated or a scan is noisy.
Search: existing Doctor `extract_recap_pdf`, `page_needs_ocr`, `convert_pdf_page_to_image`, `extract_with_ocr`, PDFium form initialization, Poppler rasterization and Tesseract.
Native option: extend the existing RECAP endpoint and native page extraction functions with an explicit physical opinion recovery option.
Gap: ordinary extraction can retain CID glyph tokens, omit visible widget values, or OCR sideways tables and noisy scans incompletely.
Decision: preserve physical page separators, prefer clean native embedded text where sufficient, recover corrupt or sparse bodies with native per-page OCR, initialize PDFium forms for the recovery path, and use orientation/confidence evidence to select the existing OCR machinery with a Poppler alternate raster for rotated exhibits. The default endpoint contract and default OCR behavior are preserved.
Duplication check: the existing Doctor endpoints and native PDF/OCR dependencies perform the extraction; no new service or corpus loader is introduced.

Root-Cause Review:
Symptom: 45 verified federal publisher originals were held after native extraction omitted body text, emitted incorrect glyphs or lost physical-page content.
Root cause: corrupt embedded text can appear long enough to win selection; PDFium without form initialization omits the filled fields; sideways exhibits and heavily noisy images need orientation and alternate image treatment to recover visible text.
Evidence: isolated EX131 exact-original endpoint replay and independent physical-page source comparison of all 45 originals. All 45 returned their physical page count and no prohibited control/replacement characters. On pages containing more than 25 independently extracted source words, minimum token presence was 0.8039. Forty-two passed the existing filing completeness classifier. One exact stamp-only edition has a separate reviewed receipt; a marked order choice and an official judgment edition with a printed/source page-count mismatch need separate source-specific resolution. The existing four default RECAP endpoint tests and the new opt-in contract regression passed on EX131.
Scope: explicit opinion body recovery requests. Existing RECAP responses remain the two legacy fields when the option is absent; default OCR settings remain unchanged. Source originals remain unchanged.
Fix strategy: use the existing page OCR path with validated visible form and physical-page handling; retain the existing route and add explicit response evidence only when requested.
Regression test: existing native default endpoint suite plus opt-in physical page/legacy shape contract, and independently compared public-original replay.
Blast radius: isolated native Doctor source offer. Deployment of this exact image uses the existing service activation and rollback process; callers must request and validate the new option.
