# Admit verified panel PDFs from the court's publication site

Native-Code-First Review:

- Need: Admit panel orders that the court publishes on its own website alongside its GovInfo archive.
- Search: Reviewed the official release list, filing stamp, source-engine docket and attachment identity, and the existing verified intake and native extraction paths.
- Native option: Extend the existing native proof binder and intake command. Preserve the existing docket, duplicates, public status, PDF digest, and search checks.
- Gap: Both commands restrict receipt URLs to GovInfo even when the panel publishes the matching stamped order directly.
- Decision: Allow the exact official HTTPS panel PDF pattern and independently bind its MDL number to the existing native docket record. Keep current GovInfo behavior and case-publication policy.
- Duplication check: No new loader, storage path, extractor, search implementation, or ingest service is needed.

Root-Cause Review:

- Symptom: Eight official panel orders are absent from the GovInfo cohort and are not yet present in the Library.
- Root cause: The intake contract accepted only GovInfo's package URL even when the court's own public release contained additional stamped orders.
- Evidence: The audited September-session release contains 13 bounded first-page stamped PDFs. Five exactly match the text of GovInfo copies already admitted. The other eight have different filing identities.
- Scope: The known official panel hostname and published MDL PDF path. The court, package, PDF MDL number, and native docket have to agree. Other hostnames, redirects, unmatched filing numbers, ambiguous dockets, and different-document receipts remain outside admission.
- Fix strategy: Extend the existing receipt validator and apply command, verify the native docket against the court PDF's case identity during preflight and application, and reuse native import and extraction under the scheduled lock.
- Regression test: Run EX131 exact source tests for valid court URLs, mismatched host, document, or docket, and continued GovInfo receipt support. Replay the frozen public evidence against the installed native and Library commands.
- Blast radius: The filename-based source check changes for one court. All writes still require the standard approved queue. Pin both tested command files and install both atomically with the Library reader release.
