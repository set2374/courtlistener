# Exact provider originals for superseded opinion editions

The installed provider original restoration command rejected any record with a main-version pointer before checking its source bytes. The December 18 committed pending queue contained 1,264 originals. The native readback identified 1,202 superseded records with a current root in the same cluster, an unrestricted docket, and a distinct original path. A historical edition's exact original can be conserved while search serves the current opinion.

Reuse the existing provider original command, native PDF header, federal archive path, byte limit and stored digest checks. For a version, verify that the parent is a current root of the same cluster whose source path does not collide with the version's path, and repeat the exact reference and lineage checks before restoring the bytes using the storage operation already used for HTML originals. Existing root PDF behavior remains unchanged. Shared paths with conflicting digest, nested or ambiguous lineage and restricted dockets stay held. No opinion rows, access flags, version relationships, indexes or vectors are changed by this command.

Regression coverage exercises distinct-path original restoration and idempotent verification, parent file preservation, crawler metadata, ambiguous linkage, shared-path digest conflicts, changes during download, invalid source digest, and the native federal archive guard.

Native-Code-First Review:
- Need: preserve exact previously published version originals in the existing source storage.
- Search: inspected cl/scrapers/management/commands/cl_restore_provider_originals.py:56 and the installed native cl/scrapers/management/commands/cl_scrape_opinions.py:1547 and :1604 in the EX131 Django engine. Checked the installed Django FileSystemStorage and native provider object SDK path through the isolated fixture and tested the existing source native guard.
- Native option: reuse existing native provider fetching, source verification and archive byte storage checks.
- Gap: the native current-edition path rejects historical version relations before original recovery.
- Decision: extend only the existing provider recovery command to qualify exact version lineage and use its existing guarded storage operation.
- Duplication check: no separate source fetcher, storage scheme, indexer or version manager.

Root-Cause Review:
- Symptom: 1,202 public distinct-path historical versions are held before source verification.
- Root cause: the original reference invariant in cl/scrapers/management/commands/cl_restore_provider_originals.py assumed all source paths belong exclusively to current opinion rows, although the native version model preserves older editions.
- Evidence: cl/scrapers/management/commands/cl_restore_provider_originals.py:56; the production provider-original-continuation-dec18.9jzhswuk/batch.C37CnXde/provider-original-restore.json receipt shows 1,257 holds after deferred candidates are exhausted, and the actual source SQL identifies 1,202 same-cluster current-root distinct paths.
- Scope: the affected class is every exact provider PDF and HTML version path with a current same-cluster root; the bounded counterexamples are restricted dockets, conflicting digests, shared parent paths and version chains.
- Fix strategy: qualify ancestry and compare all source references before using the native guarded source storage path.
- Regression test: cl/scrapers/test_provider_original_versions.py::test_distinct_version_original_restores_without_modifying_parent and test_ambiguous_lineage_or_restricted_docket_is_held, plus the isolated native database and storage test fixture covering distinct PDF and HTML versions and unchanged current roots.
- Blast radius: provider original restoration only. Existing current-edition native archive checks and all version, search and vector state remain conserved.

```root-cause
Symptom: Public superseded originals remain pending because their rows have main-version pointers.
Reproduction: The committed native queue and exact SQL lineage identify 1,202 eligible distinct paths.
Source: cl/scrapers/management/commands/cl_restore_provider_originals.py.
Why: Original recovery conflated a native version relation with a path that cannot be restored.
Fix: Validate current same-cluster ancestry and a distinct path, then reuse native exact source byte checks.
Generalization: Ambiguous lineage, wrong digests, a shared parent path and restricted dockets remain held.
```

After the first production retry, 26 originals were conserved. The remaining eligible 1,176 current roots are text-bearing but have no original path. An empty parent path cannot collide with a distinct source-proven historical path. The same-cluster root and exact source guards still apply.

## Merged federal source provenance

The subsequent exact retry restored 1,096 historical originals; 65 remaining native-guard refusals are same-cluster historical versions with combined RECAP and scanning-project provenance, one matching opinion reference, an exact federal district PACER docket path, no restricted docket alias and no RECAP document collision. The existing federal original guard requires sole RECAP provenance. The recovery command calls the native guard first and checks the same native docket/path and collision conditions for the demonstrated merged-source historical class, using the native filename and bucket primitives. This keeps active controller pins unchanged while preserving current-edition behavior. The second check repeats after download, and exact byte digest and native PDF header checks remain required. Tests cover merged-source eligibility and refusal for current opinions, missing RECAP provenance, wrong paths, restricted aliases and RECAP document collisions.

## Exact historical PDFs with a preamble or larger source object

The next terminal retry restored all 65 exact merged-source federal originals. Twelve remaining PDF refusals separated into seven publisher-byte digest mismatches and five exact historical PDFs with their header at byte offsets 2 or 137. The existing 16 MiB native per-file limit also held one 20,690,948-byte historical PDF. Direct unsigned provider reads confirmed the six exact SHA-1 digests, native Doctor PDF type, and page counts 7, 27, 28, 45, 54 and 82. Reuse the native 25,000,000-byte archive witness limit only for verified historical PDFs. A leading PDF preamble requires the existing native extension and page-count services to confirm a parseable nonempty PDF, and the exact source hash must match. No bytes are rewritten. Current-version validation, wrong hashes and non-PDF sources remain governed by the existing guard.

## Consistent docket crawler metadata on exact public originals

The terminal source retry has 70 pending references. All 56 holds were consistent dated docket crawler flags. The native model defines these fields as search-engine indexing metadata. Exact unsigned provider reads independently confirmed all 56 public originals and native SHA-1s: 45 court-website/scanning originals and 11 federal archive originals. The federal references have no shared RECAPDocument path or sealed reference. The existing recovery command now checks consistent dated crawler flags, recognized court-website or RECAP provenance, exact same-cluster lineage, all shared references, and exact source bytes. Federal paths still require the native canonical PACER docket, consistent alias metadata and no document collision. The exact byte-preserving storage operation is used for those public originals. All native indexing metadata, version links, current bodies and search access controls remain recorded. Inconsistent flags, other provenance, conflicting digests and ambiguous source paths remain held.

## Canonical bankruptcy archive originals

The consistent docket crawler correction restored 46 originals. The nine remaining federal archive guard refusals all belong to bankruptcy courts (FB), with exact native court and PACER docket keys, exact canonical source paths, consistent docket alias metadata, no shared RECAP document path, and exact public provider bytes. The native federal original helper only accepts district court jurisdiction. Reuse its native bucket and filename primitives for federal bankruptcy courts as well, retaining recognized RECAP provenance, docket identity, same-path reference checks, alias safeguards and exact digest. The bounded storage path supports current and historical bankruptcy originals without modifying native opinion access metadata.

### Distinct source editions sharing a native path

When two public court-origin records share one native filename but record different SHA1 values, the existing stored original must match the other record and the unsigned source object must match the target. Under a native row lock, allocate the target's native FileField filename using its opinion ID and exact digest. Refuse an unverified lineage, inconsistent access metadata, sealed docket, colliding document reference, incorrect content type, or either incorrect digest. Preserve the existing storage object, both opinion identities, metadata, text and version links. The same source candidate is idempotent after its native path is separated. The Library-side delta assignment must retain a native opinion-and-digest path for a same-digest metadata replay before activating this source change.

EX131 isolated native replay verifies exact PDF and HTML editions, wrong-digest refusal, preservation of the other edition and native version links, idempotent retries, and rollback. Seven production public-source pairs were independently verified as exact stored/provider digest matches before recovery.

Native-Code-First Review:
- Need: recover distinct exact public original bytes currently sharing a native opinion path.
- Search: `cl/scrapers/management/commands/cl_restore_provider_originals.py:64`, `cl/scrapers/management/commands/cl_scrape_opinions.py:567`, `cl/lib/model_helpers.py:452`, and the installed Django site-packages FileField.generate_filename and Storage.save APIs in the source engine Docker runtime.
- Native option: reuse the native Opinion FileField filename allocator, native storage service, native SHA1 and archive size guard, and the existing restoration command.
- Gap: the existing guard deliberately rejects conflicting references and cannot establish a distinct native reference even when both editions are independently proven by exact bytes.
- Decision: extend the existing restore command for the specific proven two-edition collision. Acquire native row locks and allocate an opinion-and-digest-specific native filename only after the other edition's stored digest matches.
- Duplication check: existing native storage and recovery command remain authoritative. No extra store, index, collector or separate original recovery service.

Root-Cause Review:
- Symptom: seven public provider originals remain unavailable despite the provider and native store each holding exact bytes for a different opinion edition.
- Root cause: the underlying native source identity invariant in `cl/lib/model_helpers.py:452` uses caption-derived filenames; the affected class has two opinion editions with different identities and one storage path.
- Evidence: `cl/scrapers/management/commands/cl_restore_provider_originals.py`, `cl/scrapers/test_provider_original_versions.py`, EX131 public path probe `/var/tmp/litigus-provider-path-conflicts-dec18.K7CEONLP/probe.jsonl` proved seven pairs of independent stored and unsigned provider digest matches, and the isolated native replay `/var/tmp/litigus-provider-distinct-paths-dec18.1r8EnNbE/ex131-distinct-originals.log` verified the collision class.
- Scope: two distinct recorded SHA1 values, one exact stored path, one exact public court-origin provider source, PDF or HTML, verified version relationships and consistent metadata. Refuse absent original bytes, unrelated path references, unproven version lineage, inconsistent metadata, sealed docket and incorrect content.
- Fix strategy: source-level repair in `cl/scrapers/management/commands/cl_restore_provider_originals.py` restores the general identity invariant by allocating an opinion-and-digest-specific native file field path for every verified two-edition collision. Retain exact bytes and lineage. The Library delta retention change is a prerequisite to production activation.
- Regression test: `cl/scrapers/test_provider_original_versions.py` covers the native guard entry and 16 source command regressions; `/var/tmp/litigus-provider-distinct-paths-dec18.1r8EnNbE/fixture/rehearse-ct.py` covers exact native PDF and HTML collision replay, wrong-digest refusal, alias preservation, idempotence and rollback on EX131.
- Blast radius: bounded source original references only. No opinion text, access metadata, vector, version link, docket or watermark changes. Old path and bytes remain intact for the other edition.
