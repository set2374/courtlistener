# Fourth Circuit sibling mirror recognition

## Root-Cause Review

- Symptom: the Dec. 9 sweep marked the GovInfo lane incomplete after rejecting case 26-1315.
- Root cause: the existing same-day edition guard required a court-site witness for a GovInfo candidate. The corpus carries the identical consolidated ruling in GovInfo's 26-2072 edition.
- Evidence: full-text comparison of all four pages, with both publisher docket stamps independently verified. The native witness has the matching filed date and publication status.
- Scope: bounded Fourth Circuit GovInfo routes, common caption, matching filed date and status, and an eligible searchable witness. Distinct text, an unlisted docket, and restricted dockets continue to fail.
- Fix strategy: call the matching scraper's shared stamp validator for a held GovInfo sibling before the existing writer or index path.
- Regression test: eligible sibling, differing decision text, restricted docket, and stamp for an unlisted docket.
- Blast radius: the new branch only recognizes proven duplicates. Production rollout requires the paired scraper capability and can reverse the source-engine file independently.

## Native-Code-First Review

- Need: recognize a consolidated GovInfo sibling as a duplicate witness.
- Search: inspected the Fourth Circuit native decision validator and scraper's existing exact edition comparison.
- Native option: same-day native candidate lookup, status/privacy checks, and complete stamped-page validation.
- Gap: the native validator accepted mirror candidates only when the held source was a court-site copy.
- Decision: extend the existing lookup and call the shared scraper matcher.
- Duplication check: the route uses the existing search witnesses, exception, and writer behavior.
