# Publisher qualification and original checkpoints

Some published registers list rows whose linked file conflicts with the original's court, docket, or issuance date. Sources that qualify and cache originals can ask the controller to compare cached bytes against native checkpoints on every scrape. A source can report its unqualified row count after the native command has submitted verified originals. The usual source failure path then retains the partial coverage in the operator's report.

Native-Code-First Review:

- Need: Retain verified originals and report unresolved publisher rows in the completed sweep.
- Search: Reviewed `cl/scrapers/management/commands/cl_scrape_opinions.py` and the exact installed EX131 native command and scraper dependencies, including the published-original checkpoint and invalid-document verdict.
- Native option: Reuse the existing per-source checkpoint and `CommandError` handling in `parse_and_scrape_site`.
- Gap: A source that qualifies candidates before native writes cannot report held rows through the per-document invalid handler. Ordinary sweeps do not compare cached original bytes.
- Decision: Extend the existing source and controller contract with two opt-in attributes. Reuse the native error and checkpoint paths.
- Duplication check: This adds no alternate writer, checkpoint, exception type, or coverage reporting path.

Root-Cause Review:

- Symptom: A source can ingest valid rows after holding conflicting links, while its sweep can appear complete.
- Root cause: The source conservation invariant equated the candidates supplied by the parser with the full publisher roster. The controller had no count for rows held during publisher identity qualification.
- Evidence: The Utah Business and Chancery Court catalogue contains 42 publisher rows and 33 qualified originals in the EX131 replay, including same-day distinct decisions.
- Scope: The affected class is parsers that explicitly report unqualified publisher rows or explicitly audit archived bytes. Other sources keep their usual verdict and checkpoint behavior.
- Fix strategy: Use the native checkpoint comparison when a source offers qualified original bytes. Raise the native source error after processing qualified rows when the parser reports unresolved originals.
- Regression test: The unit test in `cl/scrapers/test_publisher_qualification.py` exercises successful and held source outcomes and verifies that both run the native writer before reporting their verdict. Existing Puerto Rico checkpoint tests pass against the same controller.
- Blast radius: Both behaviors are source opt-ins. Restore the previous command under the established sweep and provider locks if necessary. Preserve stored originals and promoted source watermarks.
