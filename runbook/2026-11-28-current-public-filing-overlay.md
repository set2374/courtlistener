# Exact deployed public filing source overlay

Native-Code-First Review:

- Need: Preserve the exact source-engine public filing modules already deployed on EX131 before editing the native extraction task.
- Search: Inspected installed `cl/scrapers/tasks.py` and the three native management commands, the active Library hash manifest and the production engine base.
- Native option: Reuse the currently deployed files over the exact host base and preserve the existing task and intake route.
- Gap: The previously published command-source branch contains the verified management commands but starts from a different upstream revision of the extraction task.
- Decision: Reuse the exact four deployed files as the amendable public-source baseline. The reviewed production base remains unchanged.
- Duplication check: The future Library release still deploys the existing native path and names the exact source overlay rather than importing or vending native code.

Root-Cause Review:

- Symptom: The running native task has publisher-file and metadata handling that is absent from the ancestor of the earlier command overlay.
- Root cause: Published command overlay ancestry omits the deployed extraction source contract and its exact file checksum.
- Evidence: Copied public source hashes match the immutable Library native intake preflight and the installed files on EX131, including the dated extraction task hash.
- Scope: The affected class consists of the currently installed native public modules. This source baseline captures the existing native public filing and extraction paths over the production base. Other engine modules and upstream repository behavior are unchanged.
- Fix strategy: Preserve the exact installed source contract as a baseline and apply the focused extraction change in a subsequent commit.
- Regression test: The existing production native preflight canary and EX131 paired Library unit test attest the same command and task digest. No new runtime deployment is performed by this baseline commit.
- Blast radius: The source history records existing production code. Later runtime promotion remains gated by the tested file digests and an idle native worker.
