from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from django.test import SimpleTestCase

from cl.scrapers.management.commands import cl_scrape_opinions as scraper


class DatedArchive(list):
    court_id = "juriscraper.opinions.united_states.federal_appellate.ca10_archive"
    url = "https://www.ca10.uscourts.gov/opinion/search"
    hash = "archive-hash"
    cookies = None
    recheck_all_published_documents = True


class TenthCircuitArchiveDownloadsTest(SimpleTestCase):
    async def sweep(self, site, stored):
        command = scraper.Command()
        court = SimpleNamespace(pk="ca10")

        async def ingest(case, following_date, ocr, site, duplicates, court, **kwargs):
            (original,) = await command.get_opinions_content(
                case, site, court, duplicates, following_date,
            )
            stored.append(original[0]["download_urls"])

        with (
            patch.object(
                scraper.Court.objects, "aget", new=AsyncMock(return_value=court),
            ),
            patch.object(scraper.DupChecker, "abort_by_url_hash", return_value=False),
            patch.object(scraper.DupChecker, "update_site_hash") as promote,
            patch.object(scraper.DupChecker, "press_on"),
            patch.object(command, "ingest_a_case", new=ingest),
        ):
            try:
                await command.scrape_court(site)
            finally:
                promote.assert_not_called()

    def roster(self, replies):
        site = DatedArchive(
            {"download_urls": f"original-{i}", "case_dates": date(2026, 12, 9)}
            for i in range(3)
        )
        site.download_content = AsyncMock(side_effect=replies)
        return site

    async def test_retries_only_the_disconnected_original_after_later_rows(self):
        pdf = b"%PDF-1.6"
        for failure in (httpx.RemoteProtocolError, httpx.ReadError):
            with self.subTest(failure=failure):
                site = self.roster([failure("disconnected"), pdf, pdf, pdf])
                stored = []
                await self.sweep(site, stored)
                self.assertEqual(stored, ["original-1", "original-2", "original-0"])
                self.assertEqual(
                    [call.args[0] for call in site.download_content.await_args_list],
                    ["original-0", "original-1", "original-2", "original-0"],
                )

    async def test_exhausted_retry_stays_failed_after_later_rows_are_ingested(self):
        pdf = b"%PDF-1.6"
        disconnected = httpx.RemoteProtocolError("disconnected")
        site = self.roster([disconnected, pdf, pdf, disconnected])
        stored = []
        with self.assertRaisesRegex(
            scraper.CommandError, "1 publisher original.*after one retry",
        ):
            await self.sweep(site, stored)
        self.assertEqual(stored, ["original-1", "original-2"])
        self.assertEqual(site.download_content.await_count, 4)

    async def test_http_access_and_rate_responses_do_not_retry_in_the_archive(self):
        for status in (403, 429):
            with self.subTest(status=status):
                error = httpx.HTTPStatusError(
                    "Publisher declined request",
                    request=httpx.Request("GET", DatedArchive.url),
                    response=httpx.Response(status),
                )
                site = self.roster([error])
                stored = []
                with self.assertRaises(httpx.HTTPStatusError):
                    await self.sweep(site, stored)
                self.assertEqual(stored, [])
                site.download_content.assert_awaited_once()
