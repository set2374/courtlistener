# Verified Ninth Circuit publication editions

Native-Code-First Review:
- Need: Recognize the court's typeset replacements for already indexed signed slip orders without discarding opinion history or changing the provider's native vectors.
- Search: Inspected cl/scrapers/management/commands/cl_scrape_opinions.py, cl/scrapers/management/commands/merge_opinion_versions.py, the installed native Opinion relationships, and the existing verified public-original checkpoint path.
- Native option: Reuse the current signed-cover parser, official CDN binding, native duplicate path and stable opinion records. The native version merge changes canonical clusters, which is unnecessary for an unchanged decision.
- Gap: Equivalent publication forms can have differing PDF and extracted body hashes because pagination, footnotes and leading material change.
- Decision: Extend the existing CA9 companion check to consume optional exact evidence receipts for a published PDF and its verified native text witness. Revalidate both sides against the live source and corpus.
- Duplication check: The existing native source controller remains the only intake path. A receipt accounts for an already represented decision and creates no parallel opinion.

Root-Cause Review:
- Symptom: The same current Ninth Circuit decisions are visible in production, yet the sweep flags their typeset PDFs as unresolved editions.
- Root cause: The source publisher replaces slip PDFs with typeset editions at stable decision URLs. The intake identity invariant uses the PDF digest or extracted-text equality, so publisher reflow changes both hashes even when the court’s operative text is unchanged.
- Evidence: The December 5 comparisons verified the body and notes of three issued orders. Results identified layout markup and a renumbered footnote reference, with the cited passage verified on both pages.
- Scope: The affected class is public Ninth Circuit published decisions with both a validated source original and an independently compared native witness. Changed, ambiguous or restricted evidence remains a hold.
- Fix strategy: Preserve the verified representation invariant by checking the receipt's exact publisher URL and SHA-256, the source cover, and the current native IDs, court, date, publication status and digest-bound body.
- Regression test: Verify exact receipt admission and stale publisher bytes, stale native words, restricted or missing witnesses, and malformed configuration in the native CA9 test suite.
- Blast radius: Read-only evidence for the two feeds and two catalogue sources. Canonical text, native vectors, opinion versions and provider checkpoints are preserved. Removing the receipt configuration restores the current hold behavior.
