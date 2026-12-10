Reuse Review:
- Need: A dropped Tenth Circuit PDF connection must not prevent validation of subsequent listed releases.
- Search: Read cl/scrapers/management/commands/cl_scrape_opinions.py and cl/lib/decorators.py plus the installed Juriscraper dependency in juriscraper/AbstractSite.py and the installed HTTPX transport at site-packages/httpx/_transports/default.py. The installed downloader delegates a single GET and does not resume a roster.
- Native option: The existing per-opinion ingestion loop and PDF receiver enforce the publisher URL, duplicate, archive and index behavior.
- Gap: A disconnected PDF currently propagates to the source-level retry and abandons all later rows.
- Decision: Extend existing intake to retry the one affected original once after later rows, scoped to the dated Tenth Circuit archive and its observed transport error.
- Duplication check: The same publisher, HTTP request behavior, bytes verifier, persistence, source accounting and search paths still run.

Root Cause Review:
- Symptom: The Dec. 10 native sweep repeatedly walked the dated roster of 26 Tenth Circuit decisions without finishing.
- Root cause: Placement of transport recovery around the whole source turns a mid-roster original disconnect into a full restart.
- Evidence: The scheduler journal shows RemoteProtocolError during site.download_content and repeated checks of the same duplicate prefix. The rate-limited live readback also reproduced ReadError after 12 successful originals.
- Scope: Any original PDF in the dated Tenth Circuit archive can have this transport failure. The class is bounded to remote protocol and read errors while downloading a PDF. Counterexamples are a listing failure, HTTP 403 or 429, and the same transport failure in another source.
- Fix strategy: Retry once after processing later rows. An exhausted retry fails source accounting without marking a completed site hash.
- Regression test: cl/scrapers/test_ca10_archive_downloads.py covers the integration test for a recovered mid-roster disconnect, an exhausted retry with preserved later progress, and explicit HTTP access and rate responses.
- Blast radius: One source and one transport condition. No URL, date, permissions, dedupe or checkpoint edits. Restore the previous exact command under both writer locks to roll back.
