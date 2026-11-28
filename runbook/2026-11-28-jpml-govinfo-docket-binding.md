# Bind verified GovInfo panel filings to native MDL dockets

Native-Code-First Review:

- Need: Resolve the public filing identity carried by an official Judicial Panel on Multidistrict Litigation package to the native docket.
- Search: Reviewed the GovInfo publication package and filing stamp, native `matching_dockets`, the native PACER family checks, and the panel and provider publications.
- Native option: Continue using the native read-only docket binder, exact primary-document identity, and the existing opinion import and extraction commands.
- Gap: The GovInfo panel docket is encoded as a federal publisher package number, while the native docket displays the exact MDL number. Direct string comparison cannot identify that docket.
- Decision: Extend `matching_dockets` for the panel package grammar only, matching either native display or raw number. Keep court matching, the ambiguity limit, and subsequent policy and duplicate checks.
- Duplication check: The existing binder and importer still own all docket eligibility, persistence, extraction, and search verification. No new ingestion runner is required.

Root-Cause Review:

- Symptom: Verified GovInfo panel filings cannot enter the native corpus, whose newest existing panel decision is from 2019.
- Root cause: The native binder treats the publisher representation `1:26-F-03199` as the docket's literal presentation. The corresponding native case uses `MDL No. 3199`.
- Evidence: The official panel PDF stamp, GovInfo package metadata, and the live native docket independently agree on the case. An isolated EX131 Django test exercised the exact matcher, and a read-only production replay ran full native preflight against audited public PDFs.
- Scope: Panel packages and the exact `MDL No.` docket name. A district case containing the same digits, a shorter MDL number, or a docket in another court cannot qualify. Competing native records remain ambiguous.
- Fix strategy: Map the numeric panel docket within the native matching function and retain the existing final native policy and text verification.
- Regression test: Exercise exact Panel and district matching, a reformatted displayed docket with an exact raw number, and competing panel dockets on EX131.
- Blast radius: The management binder alone changes. Match the installed file to its reviewed digest, coordinate with the Library release under the scheduled freshness lock, and retain the prior overlay file for rollback.
