# Verified USPTO Director decisions

Native-Code-First Review:
- Need: Preserve the named Director or Acting Director and the issuing role for qualified published decisions.
- Search: Checked the pinned PTAB command, the staged original path, the native Python scraper, Juriscraper author and judge getters, and the existing native judicial metadata and Library case response.
- Native option: Supply author and judge metadata to the existing staged-opinion scraper, and compare the stored values in the native identity check.
- Gap: The current command rejects the Director roles and therefore cannot store their authority. The official source qualifier in Library PR #748 independently binds eligibility to the original PDF cover and digest.
- Decision: Extend the pinned PTAB import command to consume the reviewed source identity. Retain the same native court, file storage, extractor, indexing and duplicate checks.
- Duplication check: No independent writer, search index, database field or alternative renderer is needed.

Root-Cause Review:
- Symptom: The official catalogue contains Director decisions without matching native opinions.
- Root cause: The native source ingress accepts only Board and panel roles and omits the deciding official metadata, although the underlying schema supports it.
- Evidence: The qualified EX131 replay conserves the 203 Board inputs and proves 33 Director originals. The read-only global lookup returned no matching publisher URL or exact file hash for those 33.
- Scope: Director and Acting Director decisions with supported official originals, a named role verified on the cover, and a reviewed PTAB source identity. Board scopes, court checks and ambiguous same-day opinions retain the existing admission policy.
- Fix strategy: Set the official name and authority through the native author and judge metadata. Require the exact values for replay and readback so a preexisting Board opinion cannot satisfy Director identity.
- Regression test: Use the isolated EX131 harness for Director and Acting Director originals, an unchanged Board control, invalid authority manifests, replay with wrong signer metadata, and native index verification.
- Blast radius: Affects the reviewed PTAB writer only. Production activation requires the corresponding Library manifest requalification, native command digest pin, exact store and API visibility proof, and preexisting release rollback path.
