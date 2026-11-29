# Recover page counts for readable public PDFs that the primary parser cannot open

## Native-Code-First Review:
- Need: obtain the page count the native document service needs for PDF metadata and OCR slicing when its primary reader cannot parse a readable original.
- Search: compared the installed `doctor/tasks.py` and `doctor/views.py`, both native endpoints, and git history at the exact pinned source tree. Verified that Poppler, qpdf and PyMuPDF count the exact published original and that pypdf raises PdfStreamError.
- Native option: extend Doctor's existing `get_page_count` helper with the already-installed qpdf executable.
- Gap: the existing pypdf failure path returns zero to both the OCR and count endpoints. This left a real public opinion with readable OCR output and missing page metadata.
- Decision: keep successful primary counts and call qpdf only when that parser cannot count a PDF. Apply the existing function's zero result when the alternate parser cannot establish a count promptly.
- Duplication check: the same extraction and count endpoints still call `get_page_count`. No change to extraction IO, formats, corpus access, or network policy.

## Root-Cause Review:
- Symptom: one already-ingested public opinion held a 36-record historical court cohort because its native page_count stayed null despite readable full text.
- Root cause: Doctor's native page-count helper converts primary PDF parser errors to zero even when an existing independent parser can verify the complete page tree.
- Evidence: the exact published PDF matched SHA-256 d7471651504da3e5a64fb39215c8d212c49c74e5316c14d9130830eb10e6a625. Native count and extraction reported zero. Poppler, qpdf and PyMuPDF independently counted ten pages. The deployed source file matches upstream e4efffa86c1 byte for byte.
- Scope: this covers valid unencrypted public PDFs whose primary parser cannot confirm a positive count. Counterexamples include non-PDF formats, unreadable or empty input, parser warnings and process timeouts.
- Fix strategy: extend the existing common helper with a bounded native qpdf fallback and require a clean successful process with a positive integer count.
- Regression test: the EX131 fixture runs the exact published original, a generated well-formed PDF, non-PDF content, and simulated errors on the deployed image. Successful primary parsing never invokes the fallback.
- Blast radius: existing PDF page count and OCR metadata. Source and binary retain the BSD notices. The pinned base image and existing service dependencies support rollback.
