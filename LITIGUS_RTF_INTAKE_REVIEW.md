# Extract text from official RTF opinions

## Native-Code-First Review

- Need: let the Library index court-published opinions supplied only as RTF while retaining the original document.
- Search: checked the deployed document endpoint, its form and type detection, the PDF, HTML, Word and WordPerfect handlers, native opinion extraction and its existing storage contract. Verified the Debian UnRTF package against a court original and generated controls on EX131.
- Native option: extend Doctor's existing document text dispatcher and use Debian's packaged UnRTF. Keep the engine's native original-file, privacy, index and citation routines.
- Gap: the source engine delivers RTF to Doctor, whose document dispatcher has no RTF branch. UnRTF text mode substitutes question marks for some legal text, and UnRTF returns a success exit code after silently converting a truncated RTF.
- Decision: convert with UnRTF's HTML mode and extract its decoded body as plain text. Check the outer RTF group before invoking the converter, including escaped characters and binary control data.
- Duplication check: use the same Doctor endpoint, response contract and deployment service. Add no scraper, separate conversion service, network fetch or corpus writer for RTF.

## Root-Cause Review

- Symptom: Doctor returned no text and an unknown-extension error for an official 2021 trial opinion. The two-county court archive includes 107 RTF links.
- Root cause: the document dispatcher lacks an RTF handler. A successful converter exit alone also fails to establish that the input contains a complete document.
- Evidence: the court original with SHA-256 `924c2ecfa2553a190667cd90d046b490d2c68ed4117ab37aa49b532d647469b4` returned empty native text. UnRTF read its caption, docket and final order. A truncated copy returned exit zero and a generated Unicode control lost characters with UnRTF text mode.
- Scope: applies to uploaded RTF documents with an intact outer group and to both cases of the filename extension. Covers the generated markup for accented letters, punctuation and formatted table cells. Incomplete, invalid and empty inputs return an extraction error.
- Fix strategy: reject an incomplete RTF before conversion, retain its original bytes, and pass successful decoded text through the established extraction contract. Bound the converter runtime and suppress embedded picture extraction.
- Regression test: exercise the existing HTTP entry point with valid RTF, mixed-case extensions, escaped braces, non-ASCII text, adjacent table cells and a truncated file. Verify the exact court original and existing PDF, Word and WordPerfect fixtures on EX131.
- Blast radius: the added RTF dispatch and the Doctor build dependency. Revert to the prior pinned image to roll back. The PDF page counter, provider checkpoints, vector inventory and corpus writers retain their existing behavior.

The amd64 image installs the exact Debian UnRTF 0.21.13-1 package and checks its SHA-256 from Debian's signed package index. Debian records this release as fixing the advisory involving RTF file content. The converter reads the already-validated document on standard input using only constant flags, so a document never supplies CLI filename or search-path values. Its license notices and [corresponding Debian source](https://packages.debian.org/source/forky/unrtf) are available. See the [Debian security tracker](https://security-tracker.debian.org/tracker/source-package/unrtf).
