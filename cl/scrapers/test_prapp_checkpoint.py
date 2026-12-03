"""Regression tests for the Puerto Rico publisher ledger in the native command."""
from datetime import date
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

import httpx

from cl.scrapers.management.commands import cl_scrape_opinions as scraper


PUBLISHER = "https://www.poderjudicial.pr/ta/2026"
FILING_DATE = date(2026, 10, 14)
PDF = b"%PDF-1.5\nsynthetic PDF"


def filing(docket, filed=FILING_DATE, suffix=""):
    return {
        "case_dates": filed,
        "docket_numbers": docket,
        "download_urls": f"{PUBLISHER}/{docket}-{filed:%d%m%Y}{suffix}.PDF",
    }


class FakeSite(list):
    court_id = scraper.PUERTO_RICO_LEDGER
    url = "https://www.poderjudicial.pr/test-ledger"
    hash = "synthetic-ledger"
    cookies = None


class LedgerCheckpointTest(TestCase):
    def test_checkpoint_binds_corrected_url_to_publisher_row(self):
        item = filing("TA2026CE01002", suffix="6")
        candidates = scraper.Command.puerto_rico_corrected_urls(item)
        corrected = "https://dts.poderjudicial.pr/ta/2026/TA2026CE01002-14102026.PDF"
        self.assertIn(corrected, candidates)
        pdf_rows = Mock()
        pdf_rows.annotate.return_value.values_list.return_value.iterator.return_value = [
            (corrected, "prapp", item["docket_numbers"], FILING_DATE, 123, "a"*40, "public.pdf", 500)
        ]
        with patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=pdf_rows))) as opinions:
            with patch.object(scraper, "default_storage", exists=Mock(return_value=True)):
                actual = scraper.Command.published_original_checkpoint(
                    [item], SimpleNamespace(pk="prapp"), puerto_rico_ledger=True
                )
        self.assertEqual(actual, {item["download_urls"]: (123, "a"*40, 500)})
        self.assertIn(corrected, opinions.objects.filter.call_args.kwargs["download_url__in"])

    def test_checkpoint_validates_court_date_and_docket_for_corrected_url(self):
        item = filing("TA2026CE01002", suffix="6")
        corrected = scraper.Command.puerto_rico_corrected_urls(item)[0]
        for court, docket, filed in (
            ("pr", item["docket_numbers"], FILING_DATE),
            ("prapp", "TA2026CE01003", FILING_DATE),
            ("prapp", item["docket_numbers"], date(2026, 10, 15)),
        ):
            with self.subTest(court=court, docket=docket, filed=filed):
                pdf_rows = Mock()
                pdf_rows.annotate.return_value.values_list.return_value.iterator.return_value = [
                    (corrected, court, docket, filed, 123, "a"*40, "public.pdf", 500)
                ]
                with patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=pdf_rows))):
                    with self.assertRaises(scraper.CommandError):
                        scraper.Command.published_original_checkpoint(
                            [item], SimpleNamespace(pk="prapp"), puerto_rico_ledger=True
                        )

    def test_url_repair_excludes_unrelated_paths_and_hosts(self):
        item = filing("TA2026CE01002", suffix="6")
        for bad in (item["download_urls"].replace("www.poderjudicial.pr", "elsewhere.invalid"),
                    item["download_urls"] + "?version=1",
                    item["download_urls"].replace("141020266", "151020266"),
                    item["download_urls"].replace("266.PDF", "267.PDF")):
            with self.subTest(url=bad):
                self.assertEqual(scraper.Command.puerto_rico_corrected_urls(
                    dict(item, download_urls=bad)
                ), ())

    def test_duplicate_requires_a_full_docket_token_and_exact_court_and_date(self):
        item = filing("TA2026CE01002")
        rows = Mock()
        rows.exists.return_value = True
        candidates = rows.filter.return_value.annotate.return_value.values_list
        candidates.return_value = [("TA2026CE01011", "CONSOLIDADO CON TA2026CE01002.", "opinion.pdf")]
        with patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=rows))):
            with patch.object(scraper, "default_storage", exists=Mock(return_value=True)):
                self.assertTrue(scraper.Command.puerto_rico_duplicate(
                    item, SimpleNamespace(pk="prapp"), "a"*40
                ))
                rows.filter.assert_called_with(
                    cluster__docket__court_id="prapp",
                    cluster__date_filed=FILING_DATE,
                    main_version_id__isnull=True,
                )
                candidates.return_value = [("TA2026CE01011", "TA2026CE010021", "opinion.pdf")]
                with self.assertRaises(scraper.InvalidDocumentError):
                    scraper.Command.puerto_rico_duplicate(item, SimpleNamespace(pk="prapp"), "a"*40)
                candidates.return_value = []
                with self.assertRaises(scraper.InvalidDocumentError):
                    scraper.Command.puerto_rico_duplicate(item, SimpleNamespace(pk="prapp"), "a"*40)
                rows.exists.return_value = False
                self.assertFalse(scraper.Command.puerto_rico_duplicate(
                    item, SimpleNamespace(pk="prapp"), "b"*40
                ))


class LedgerSweepTest(IsolatedAsyncioTestCase):
    async def test_exact_and_consolidated_rows_do_not_hide_older_missing_rows(self):
        command = scraper.Command()
        cached = filing("TA2026CE01000")
        consolidated = filing("TA2026CE01001")
        missing = filing("TA2026CE01002", date(2026, 10, 13))
        new = filing("TA2026CE01003", date(2026, 10, 12))
        site = FakeSite([cached, consolidated, missing, new])
        error = httpx.HTTPStatusError(
            "Not found", request=httpx.Request("GET", missing["download_urls"]),
            response=httpx.Response(404)
        )
        site.download_content = AsyncMock(side_effect=[PDF, error, PDF])
        court = SimpleNamespace(pk="prapp")
        duplicate = Mock(side_effect=[True, False])
        held = {cached["download_urls"]: (123, "a"*40, 500)}
        with (
            patch.object(scraper, "Court", objects=SimpleNamespace(aget=AsyncMock(return_value=court))),
            patch.object(command, "published_original_checkpoint", return_value=held),
            patch.object(command, "puerto_rico_duplicate", duplicate),
            patch.object(command, "ingest_a_case", new_callable=AsyncMock) as ingest,
            patch.object(scraper.DupChecker, "abort_by_url_hash", return_value=False),
            patch.object(scraper.DupChecker, "update_site_hash") as update_hash,
        ):
            with self.assertRaisesRegex(scraper.CommandError, "1 opinion"):
                await command.scrape_court(site)
        update_hash.assert_not_called()
        self.assertEqual(
            [call.args[0] for call in site.download_content.await_args_list],
            [entry["download_urls"] for entry in (consolidated, missing, new)],
        )
        ingest.assert_awaited_once()
        added = ingest.await_args.args[0]
        self.assertEqual(added["docket_numbers"], new["docket_numbers"])
        self.assertEqual(added["content"], PDF)
        self.assertTrue(ingest.await_args.args[4].full_crawl)

    async def test_access_and_retry_after_are_not_treated_as_missing(self):
        item = filing("TA2026CE01002")
        for status, headers in ((403, {}), (429, {}), (503, {"Retry-After":"120"}),
                                (404, {"Retry-After":"120"})):
            with self.subTest(status=status):
                error = httpx.HTTPStatusError(
                    "Cannot proceed", request=httpx.Request("GET", item["download_urls"]),
                    response=httpx.Response(status, headers=headers)
                )
                site = SimpleNamespace(download_content=AsyncMock(side_effect=error))
                with self.assertRaises(httpx.HTTPStatusError):
                    await scraper.Command.puerto_rico_original(site, item)
                site.download_content.assert_awaited_once()

    async def test_publisher_html_and_external_urls_are_rejected(self):
        item = filing("TA2026CE01002")
        site = SimpleNamespace(download_content=AsyncMock(return_value=b"<html>error</html>"))
        with self.assertRaises(scraper.InvalidDocumentError):
            await scraper.Command.puerto_rico_original(site, item)
        site.download_content.assert_awaited_once()
        site.download_content.reset_mock()
        with self.assertRaises(scraper.InvalidDocumentError):
            await scraper.Command.puerto_rico_original(
                site, dict(item, download_urls="https://elsewhere.invalid/fake.pdf")
            )
        site.download_content.assert_not_awaited()
