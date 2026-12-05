# Checkpoints for qualified publisher archives

Native-Code-First Review:
- Need: Keep exact original checkpoints for historical publisher URL variants while continuing through verified cases when one existing row is inconsistent or private.
- Search: Checked cl/scrapers/management/commands/cl_scrape_opinions.py, the installed EX131 native controller and its storage and duplicate-check dependencies, and the replay results for the Delaware Superior register. The engine already writes originals with Django storage and previously restored one Delaware file at its recorded path.
- Native option: Extend the native checkpoint, content validation, duplicate check, and per-source incomplete verdict.
- Gap: The checkpoint looks up one URL spelling by default. An opt-in source whose archive includes legacy spellings needs a safe way to reuse those records and count unresolved rows.
- Decision: Extend the existing native archive checkpoint for sources that qualify the original. Reuse the native writer and storage and leave other checkpoint behavior intact.
- Duplication check: There is one native write path and one completeness verdict. Aliases and hold accounting are inputs to the existing checkpoint.

Root-Cause Review:
- Symptom: The larger Superior register includes duplicate file pointers and conflicting or privacy-held existing rows. A single strict conflict terminates an otherwise verifiable archive scan.
- Root cause: The source conservation invariant assumes one URL spelling and one valid active copy for every publisher original. Database editions may record legacy spellings or a same-day decision from a different source.
- Evidence: The 1,158-row EX131 archive includes older HTTP and HTTPS aliases and public, private and conflicting copies. The live read-only preview identified 788 single, public exact-identity rows with absent originals. There are distinct verified same-docket, same-date originals with separate publisher IDs. The replay establishes exact publisher, docket and filing identity before treating a row as covered.
- Scope: The affected class is archives that opt into original qualification and provide their own publisher alias and docket-family rules. Standard state sources and the Puerto Rico ledger preserve their existing behavior.
- Fix strategy: Enforce the publisher identity and original-byte invariant. Resolve scoped aliases, count exact public copies once after verifying the stored original when multiple copies exist, keep conflicts on hold, restore an absent exact public original only if its current publisher bytes and all existing path references agree, compare new original hashes, and allow distinct same-day publisher originals only when their existing editions belong to the same verified docket family.
- Regression test: The unit test in cl/scrapers/test_qualified_archive.py exercises exact alias control, byte conflicts, held private copies, original-file restoration and refusal, unrelated same-day editions, and continuation after a single unresolved record. The existing Puerto Rico and original-qualification tests also exercise the shared controller.
- Blast radius: The opt-in source keeps eligible writes while reporting a failing source verdict for holds. Roll back the exact shared command under the same writer locks. Never release privacy restrictions, move provider watermarks or recreate historical vectors.
