# Size bound for verified federal archive originals

The existing native guard already verifies source witnesses up to 25,000,000 bytes. A qualified federal archive original can use that bound after the existing court, docket-family, exact path, privacy and ownership checks. The ordinary opinion PDF limit remains 16 MiB. The federal original command uses one limit for source reads, writes and repeat verification. A file outside the limit is refused before any storage write.

The source-offer base is `5576cdbde2a7f444205d721dc06b3f1ad6a02f62`. Apply the two changed command files together using the existing paired deployment procedure. The SHA-256 manifest in `docs/paired-nightly-engine-overlays.sha256` binds all eight engine files. The engine, its source and its existing build and deployment materials remain under the GNU Affero General Public License.

Native-Code-First Review:

- Need: Restore exact federal archive decision originals that are larger than the ordinary PDF limit.
- Search: Reviewed `cl/scrapers/management/commands/cl_scrape_opinions.py`, `cl_restore_provider_originals.py`, the current archive byte guards and the existing larger-witness verification.
- Native option: Reuse the 25,000,000 byte witness ceiling and the native archive writer and digest checker.
- Gap: The provider download and storage verification inherited the ordinary 16 MiB bound even after the native federal archive identity passed.
- Decision: Extend the current native writer and command to share the proven byte bound for qualified federal archive paths. Preserve the ordinary limit.
- Duplication check: Reuse the same native path guard, media storage, response reader and digest verifier. The change creates no alternate storage path.

Root-Cause Review:

- Symptom: Two exact federal originals of 20,163,039 and 23,456,097 bytes were refused before restoration.
- Root cause: The source reader and stored-file invariant used the ordinary size ceiling for every qualified original, including uniquely identified federal archives.
- Evidence: The EX131 source receipts bind both original lengths to exact provider and stored SHA-1 identities. Existing covered code also checks 25,000,000 byte publisher witnesses.
- Scope: The affected class is a current federal district court original whose canonical archive path, owner, source digest and docket family all qualify. Counterexamples include attachment paths, protected families, regular PDFs over 16 MiB, and archives over 25,000,000 bytes.
- Fix strategy: Derive one canonical bound within the existing native command and enforce it before reading or writing. Verify repeat storage against the same size and digest contract.
- Regression test: The EX131 PostgreSQL replay covers both witnessed sizes, the inclusive federal ceiling, excessive response length, ordinary-path refusal, validation without source requests, preserved records and repeat restore without replacing the original.
- Blast radius: The two native command files govern the scoped storage behavior. Apply or roll back the pair under the current writer locks. Existing archive identity and privacy gates remain in force.
